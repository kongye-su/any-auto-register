"""Grok (x.ai) browser registration flow using Camoufox."""
from __future__ import annotations

import random
import string
import time
from typing import Callable, Optional
from urllib.parse import urlparse

from camoufox.sync_api import Camoufox

ACCOUNTS_URL = "https://accounts.x.ai"
SIGNUP_URL = f"{ACCOUNTS_URL}/sign-up?redirect=grok-com"

MOUSE_EVENT_PATCH = """
(function() {
    const offsetX = Math.floor(Math.random() * 401) + 800;
    const offsetY = Math.floor(Math.random() * 301) + 400;
    const patch = (proto) => {
        if (!proto) return;
        Object.defineProperty(proto, 'screenX', {
            get: function() { return this.clientX + offsetX; },
            configurable: true
        });
        Object.defineProperty(proto, 'screenY', {
            get: function() { return this.clientY + offsetY; },
            configurable: true
        });
    };
    patch(MouseEvent.prototype);
    patch(window.PointerEvent && PointerEvent.prototype);
})();
"""


def _build_proxy_config(proxy: Optional[str]) -> Optional[dict]:
    if not proxy:
        return None
    parsed = urlparse(proxy)
    if not parsed.scheme or not parsed.hostname or not parsed.port:
        return {"server": proxy}
    config = {"server": f"{parsed.scheme}://{parsed.hostname}:{parsed.port}"}
    if parsed.username:
        config["username"] = parsed.username
    if parsed.password:
        config["password"] = parsed.password
    return config


def _safe_wait(page, ms: int) -> None:
    try:
        page.wait_for_timeout(ms)
    except Exception:
        time.sleep(max(ms, 0) / 1000)


def _mouse_click_target(
    page,
    target: dict,
    *,
    log_fn: Callable[[str], None] = print,
    label: str = "Grok target",
) -> bool:
    try:
        x = float(target.get("x") or 0)
        y = float(target.get("y") or 0)
        if x <= 0 or y <= 0:
            return False
        page.mouse.move(x, y)
        _safe_wait(page, 120)
        page.mouse.click(x, y)
        return True
    except Exception as exc:
        log_fn(f"{label} mouse click failed: {exc}")
        return False


def _get_cookies(page, names: list[str]) -> dict:
    return {c["name"]: c["value"] for c in page.context.cookies() if c["name"] in names}


def _rand_name(length: int = 6) -> str:
    return "".join(random.choices(string.ascii_lowercase, k=length)).capitalize()


def _is_turnstile_visible(page) -> bool:
    try:
        for frame in page.frames:
            if "challenges.cloudflare.com" in str(frame.url or ""):
                return True
        return bool(
            page.evaluate(
                """() => {
                    return [...document.querySelectorAll('iframe')]
                        .some((frame) => String(frame.src || '').includes('challenges.cloudflare.com'));
                }"""
            )
        )
    except Exception:
        return False


def _click_turnstile_in_iframe(page, log_fn: Callable[[str], None] = print) -> bool:
    deadline = time.time() + 15
    cf_frame = None
    while time.time() < deadline:
        for frame in page.frames:
            if "challenges.cloudflare.com" in str(frame.url or ""):
                cf_frame = frame
                break
        if cf_frame:
            break
        time.sleep(0.5)

    if not cf_frame:
        return False

    iframe_el = None
    for el in page.query_selector_all("iframe"):
        try:
            if "cloudflare.com" in str(el.get_attribute("src") or ""):
                iframe_el = el
                break
        except Exception:
            continue
    if iframe_el is None:
        try:
            iframe_el = cf_frame.frame_element()
        except Exception:
            iframe_el = None

    if iframe_el is not None:
        try:
            box = None
            for _ in range(10):
                current = iframe_el.bounding_box()
                if current and current["height"] > 10 and current["y"] > 0:
                    box = current
                    break
                time.sleep(1)
            if box:
                cx = box["x"] + 24
                cy = box["y"] + box["height"] / 2
                page.mouse.move(cx + random.randint(-5, 5), cy + random.randint(-3, 3))
                time.sleep(random.uniform(0.1, 0.25))
                page.mouse.down()
                time.sleep(random.uniform(0.08, 0.15))
                page.mouse.up()
                log_fn("Clicked Grok Turnstile iframe checkbox")
                time.sleep(2)
                return True
        except Exception as exc:
            log_fn(f"Grok Turnstile coordinate click failed: {exc}")

    try:
        cf_frame.locator("body").click(position={"x": 24, "y": 32}, timeout=5000)
        log_fn("Clicked Grok Turnstile frame body")
        return True
    except Exception as exc:
        log_fn(f"Grok Turnstile frame click failed: {exc}")
        return False


def _read_turnstile_token(page) -> str:
    try:
        token = page.evaluate(
            """() => {
try {
  const byInput = String((document.querySelector('input[name="cf-turnstile-response"]') || {}).value || '').trim();
  if (byInput) return byInput;
  if (window.turnstile && typeof window.turnstile.getResponse === 'function') {
    return String(window.turnstile.getResponse() || '').trim();
  }
  return '';
} catch (e) {
  return '';
}
}"""
        )
        return str(token or "").strip()
    except Exception:
        return ""


def _sync_turnstile_token(page, token: str) -> int:
    token = str(token or "").strip()
    if not token:
        return 0
    try:
        synced = page.evaluate(
            """(token) => {
const cfInput = document.querySelector('input[name="cf-turnstile-response"]');
if (!cfInput || !token) return 0;
const nativeSetter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value')?.set;
if (nativeSetter) nativeSetter.call(cfInput, token);
else cfInput.value = token;
cfInput.dispatchEvent(new Event('input', { bubbles: true }));
cfInput.dispatchEvent(new Event('change', { bubbles: true }));
return String(cfInput.value || '').trim().length;
}""",
            token,
        )
        return int(synced or 0)
    except Exception:
        return 0


def _reuse_turnstile_token(page, log_fn: Callable[[str], None] = print) -> bool:
    token = _read_turnstile_token(page)
    _safe_wait(page, 1000)
    if len(token) < 80:
        _click_turnstile_in_iframe(page, log_fn)
        deadline = time.time() + 12
        while time.time() < deadline:
            token = _read_turnstile_token(page)
            if len(token) >= 80:
                break
            _safe_wait(page, 500)
    if len(token) < 80:
        log_fn(f"Grok Turnstile token still unavailable, length={len(token)}")
        return False
    synced = _sync_turnstile_token(page, token)
    log_fn(f"Grok Turnstile token synced, length={synced}")
    return synced >= 80


def _click_email_signup_button(
    page,
    *,
    timeout: int = 10,
    log_fn: Callable[[str], None] = print,
) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        target = page.evaluate(
            r"""() => {
function isVisible(node) {
    if (!node) return false;
    const style = window.getComputedStyle(node);
    if (style.display === 'none' || style.visibility === 'hidden' || style.opacity === '0') return false;
    const rect = node.getBoundingClientRect();
    return rect.width > 0 && rect.height > 0;
}
function nodeText(node) {
    return [
        node.innerText,
        node.textContent,
        node.getAttribute('aria-label'),
        node.getAttribute('title'),
        node.getAttribute('href'),
    ].filter(Boolean).join(' ').replace(/\s+/g, ' ').trim();
}
function scoreEntry(node) {
    const compact = nodeText(node).replace(/\s+/g, '');
    const lower = compact.toLowerCase();
    if (compact.includes('使用邮箱注册')) return 100;
    if (lower.includes('signupwithemail')) return 95;
    if (lower.includes('continuewithemail')) return 90;
    if (lower.includes('email') && (lower.includes('sign') || lower.includes('continue') || lower.includes('use') || lower.includes('with'))) return 80;
    if (lower === 'email' || lower.includes('邮箱')) return 70;
    return 0;
}
const candidates = Array.from(document.querySelectorAll('button, a, [role="button"]'))
    .filter((node) => isVisible(node) && !node.disabled && node.getAttribute('aria-disabled') !== 'true')
    .map((node) => ({ node, score: scoreEntry(node), text: nodeText(node) }))
    .filter((item) => item.score > 0)
    .sort((a, b) => b.score - a.score);
const item = candidates[0] || null;
if (!item) {
    return {
        found: false,
        candidates: Array.from(document.querySelectorAll('button, a, [role="button"]'))
            .filter((node) => isVisible(node))
            .map((node) => nodeText(node))
            .filter(Boolean)
            .slice(0, 8),
    };
}
item.node.scrollIntoView({ block: 'center', inline: 'center' });
const rect = item.node.getBoundingClientRect();
return {
    found: true,
    text: item.text || '',
    x: rect.left + rect.width / 2,
    y: rect.top + rect.height / 2,
};
}"""
        )
        if isinstance(target, dict) and target.get("found"):
            text = str(target.get("text") or "")
            x = float(target.get("x") or 0)
            y = float(target.get("y") or 0)
            page.mouse.move(x, y)
            _safe_wait(page, 120)
            page.mouse.click(x, y)
            detail = f": {text}" if text else ""
            log_fn(f"Clicked Grok email sign-up entry{detail}")
            _safe_wait(page, 1500)
            return True
        if isinstance(target, dict) and target.get("candidates"):
            log_fn(f"Grok email sign-up entry not matched; visible actions: {target.get('candidates')}")
        _safe_wait(page, 1000)
    return False


def _submit_email(
    page,
    email: str,
    *,
    timeout: int = 45,
    log_fn: Callable[[str], None] = print,
) -> None:
    deadline = time.time() + timeout
    last_reclick_time = 0.0
    last_snapshot = None

    while time.time() < deadline:
        filled = page.evaluate(
            r"""(email) => {
function isVisible(node) {
    if (!node) return false;
    const style = window.getComputedStyle(node);
    if (style.display === 'none' || style.visibility === 'hidden' || style.opacity === '0') return false;
    const rect = node.getBoundingClientRect();
    return rect.width > 0 && rect.height > 0;
}
function textOf(node) {
    return [
        node.innerText,
        node.textContent,
        node.getAttribute('aria-label'),
        node.getAttribute('title'),
        node.getAttribute('placeholder'),
        node.getAttribute('data-testid'),
        node.getAttribute('name'),
        node.getAttribute('id'),
        node.getAttribute('autocomplete'),
    ].filter(Boolean).join(' ').replace(/\s+/g, ' ').trim();
}
function describeInput(node) {
    return [
        `type=${node.getAttribute('type') || ''}`,
        `name=${node.getAttribute('name') || ''}`,
        `id=${node.getAttribute('id') || ''}`,
        `placeholder=${node.getAttribute('placeholder') || ''}`,
        `aria=${node.getAttribute('aria-label') || ''}`,
        `testid=${node.getAttribute('data-testid') || ''}`,
    ].join(' ').replace(/\s+/g, ' ').trim().slice(0, 160);
}
function emailCandidates() {
    const direct = Array.from(document.querySelectorAll('input[data-testid="email"], input[name="email"], input[type="email"], input[autocomplete="email"], input[placeholder*="mail" i], input[aria-label*="mail" i]'));
    const all = Array.from(document.querySelectorAll('input, textarea'));
    for (const node of all) {
        const type = (node.getAttribute('type') || '').toLowerCase();
        if (['hidden', 'submit', 'button', 'checkbox', 'radio', 'file', 'search'].includes(type)) continue;
        const meta = textOf(node).toLowerCase();
        if (meta.includes('email') || meta.includes('e-mail') || meta.includes('mail') || meta.includes('邮箱') || meta.includes('电子邮件')) {
            direct.push(node);
        }
    }
    return Array.from(new Set(direct));
}
const visibleInputs = Array.from(document.querySelectorAll('input, textarea'))
    .filter((node) => isVisible(node) && !node.disabled && !node.readOnly)
    .map(describeInput)
    .slice(0, 8);
const visibleActions = Array.from(document.querySelectorAll('button, a, [role="button"]'))
    .filter((node) => isVisible(node) && !node.disabled && node.getAttribute('aria-disabled') !== 'true')
    .map(textOf)
    .filter(Boolean)
    .slice(0, 10);
const input = emailCandidates().find((node) => isVisible(node) && !node.disabled && !node.readOnly) || null;
if (!input) {
    return { state: 'not-ready', url: location.href, title: document.title, inputs: visibleInputs, buttons: visibleActions };
}
input.focus();
input.click();
const valueProto = input instanceof HTMLTextAreaElement ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
const valueSetter = Object.getOwnPropertyDescriptor(valueProto, 'value')?.set;
const tracker = input._valueTracker;
if (tracker) tracker.setValue('');
if (valueSetter) valueSetter.call(input, email); else input.value = email;
input.dispatchEvent(new InputEvent('beforeinput', { bubbles: true, data: email, inputType: 'insertText' }));
input.dispatchEvent(new InputEvent('input', { bubbles: true, data: email, inputType: 'insertText' }));
input.dispatchEvent(new Event('change', { bubbles: true }));
const inputType = (input.getAttribute('type') || '').toLowerCase();
const isValid = inputType !== 'email' || input.checkValidity();
if ((input.value || '').trim() !== email || !isValid) {
    return { state: 'fill-failed', value: input.value || '', valid: isValid, input: describeInput(input), url: location.href };
}
input.blur();
return { state: 'filled', input: describeInput(input), url: location.href };
}""",
            email,
        )
        state = filled.get("state") if isinstance(filled, dict) else filled
        if isinstance(filled, dict):
            last_snapshot = filled

        if state == "not-ready":
            now = time.time()
            if now - last_reclick_time >= 3:
                _click_email_signup_button(page, timeout=1, log_fn=log_fn)
                last_reclick_time = now
            _safe_wait(page, 500)
            continue

        if state != "filled":
            log_fn(f"Grok email input not filled yet: {filled}")
            _safe_wait(page, 500)
            continue

        _safe_wait(page, 800)
        clicked = page.evaluate(
            r"""() => {
function isVisible(node) {
    if (!node) return false;
    const style = window.getComputedStyle(node);
    if (style.display === 'none' || style.visibility === 'hidden' || style.opacity === '0') return false;
    const rect = node.getBoundingClientRect();
    return rect.width > 0 && rect.height > 0;
}
function textOf(node) {
    return [
        node.innerText,
        node.textContent,
        node.getAttribute('aria-label'),
        node.getAttribute('title'),
        node.getAttribute('placeholder'),
        node.getAttribute('data-testid'),
        node.getAttribute('name'),
        node.getAttribute('id'),
        node.getAttribute('autocomplete'),
    ].filter(Boolean).join(' ').replace(/\s+/g, ' ').trim();
}
function emailCandidates() {
    const direct = Array.from(document.querySelectorAll('input[data-testid="email"], input[name="email"], input[type="email"], input[autocomplete="email"], input[placeholder*="mail" i], input[aria-label*="mail" i]'));
    const all = Array.from(document.querySelectorAll('input, textarea'));
    for (const node of all) {
        const type = (node.getAttribute('type') || '').toLowerCase();
        if (['hidden', 'submit', 'button', 'checkbox', 'radio', 'file', 'search'].includes(type)) continue;
        const meta = textOf(node).toLowerCase();
        if (meta.includes('email') || meta.includes('e-mail') || meta.includes('mail') || meta.includes('邮箱') || meta.includes('电子邮件')) {
            direct.push(node);
        }
    }
    return Array.from(new Set(direct));
}
const input = emailCandidates().find((node) => isVisible(node) && !node.disabled && !node.readOnly) || null;
if (!input || !(input.value || '').trim()) return false;
const inputType = (input.getAttribute('type') || '').toLowerCase();
if (inputType === 'email' && !input.checkValidity()) return false;
const buttons = Array.from(document.querySelectorAll('button[type="submit"], button, [role="button"], input[type="submit"]'))
    .filter((node) => isVisible(node) && !node.disabled && node.getAttribute('aria-disabled') !== 'true');
const submitButton = buttons.find((node) => {
    const text = textOf(node).replace(/\s+/g, '');
    const lower = text.toLowerCase();
    return (
        text === '注册' ||
        text.includes('注册') ||
        text.includes('继续') ||
        text.includes('下一步') ||
        text.includes('确认') ||
        lower.includes('signup') ||
        lower.includes('sign up') ||
        lower.includes('continue') ||
        lower.includes('next') ||
        lower.includes('createaccount') ||
        lower.includes('submit')
    );
});
if (submitButton) {
    submitButton.click();
    return textOf(submitButton) || true;
}
const form = input.closest('form');
if (form) {
    if (form.requestSubmit) form.requestSubmit();
    else form.dispatchEvent(new Event('submit', { bubbles: true, cancelable: true }));
    return 'form-submit';
}
input.focus();
input.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', code: 'Enter', bubbles: true, cancelable: true }));
input.dispatchEvent(new KeyboardEvent('keyup', { key: 'Enter', code: 'Enter', bubbles: true, cancelable: true }));
return 'enter';
}"""
        )
        if clicked:
            log_fn(f"Submitted Grok email: {email}")
            return
        _safe_wait(page, 500)

    if isinstance(last_snapshot, dict):
        inputs = " | ".join(last_snapshot.get("inputs", [])[:6])
        buttons = " | ".join(last_snapshot.get("buttons", [])[:8])
        url = last_snapshot.get("url", "")
        raise RuntimeError(f"Grok email form not ready: url={url}; inputs={inputs or 'none'}; buttons={buttons or 'none'}")
    raise RuntimeError("Grok email form not ready")


def _submit_otp(
    page,
    code: str,
    *,
    timeout: int = 180,
    log_fn: Callable[[str], None] = print,
) -> str:
    clean_code = str(code or "").replace("-", "").strip()
    if not clean_code:
        raise RuntimeError("Grok verification code is empty")

    deadline = time.time() + timeout
    while time.time() < deadline:
        filled = page.evaluate(
            r"""(code) => {
code = String(code || '').trim();
if (!code) return 'empty-code';
function isVisible(node) {
    if (!node) return false;
    const style = window.getComputedStyle(node);
    if (style.display === 'none' || style.visibility === 'hidden' || style.opacity === '0') return false;
    const rect = node.getBoundingClientRect();
    return rect.width > 0 && rect.height > 0;
}
function setInputValue(input, value) {
    const nativeSetter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value')?.set;
    const tracker = input._valueTracker;
    if (tracker) tracker.setValue('');
    if (nativeSetter) nativeSetter.call(input, value);
    else input.value = value;
    input.dispatchEvent(new InputEvent('beforeinput', { bubbles: true, data: value, inputType: 'insertText' }));
    input.dispatchEvent(new InputEvent('input', { bubbles: true, data: value, inputType: 'insertText' }));
    input.dispatchEvent(new Event('change', { bubbles: true }));
}
const aggregate = Array.from(document.querySelectorAll(
    'input[data-input-otp="true"], input[name="code"], input[autocomplete="one-time-code"], input[inputmode="numeric"], input[inputmode="text"]'
)).find((node) => isVisible(node) && !node.disabled && !node.readOnly && Number(node.maxLength || 6) > 1);
if (aggregate) {
    aggregate.focus();
    aggregate.click();
    setInputValue(aggregate, code);
    return String(aggregate.value || '').replace(/\s+/g, '') ? 'filled-aggregate' : 'aggregate-failed';
}
const otpBoxes = Array.from(document.querySelectorAll('input')).filter((node) => {
    if (!isVisible(node) || node.disabled || node.readOnly) return false;
    const maxLength = Number(node.maxLength || 0);
    const ac = String(node.autocomplete || '').toLowerCase();
    return maxLength === 1 || ac === 'one-time-code';
});
if (otpBoxes.length >= code.length) {
    for (let i = 0; i < code.length; i += 1) {
        const ch = code[i] || '';
        const box = otpBoxes[i];
        box.focus();
        box.click();
        setInputValue(box, ch);
        box.dispatchEvent(new KeyboardEvent('keydown', { bubbles: true, key: ch }));
        box.dispatchEvent(new KeyboardEvent('keyup', { bubbles: true, key: ch }));
    }
    const merged = otpBoxes.slice(0, code.length).map((x) => String(x.value || '').trim()).join('');
    return merged.length ? 'filled-boxes' : 'boxes-failed';
}
return 'not-ready';
}""",
            clean_code,
        )

        if filled == "not-ready":
            _safe_wait(page, 500)
            continue
        if "failed" in str(filled):
            log_fn(f"Grok OTP fill failed: {filled}")
            _safe_wait(page, 500)
            continue

        clicked = page.evaluate(
            r"""() => {
function isVisible(node) {
    if (!node) return false;
    const style = window.getComputedStyle(node);
    if (style.display === 'none' || style.visibility === 'hidden' || style.opacity === '0') return false;
    const rect = node.getBoundingClientRect();
    return rect.width > 0 && rect.height > 0;
}
const buttons = Array.from(document.querySelectorAll('button[type="submit"], button')).filter((node) => {
    return isVisible(node) && !node.disabled && node.getAttribute('aria-disabled') !== 'true';
});
const btn = buttons.find((node) => {
    const t = (node.innerText || node.textContent || '').replace(/\s+/g, '').toLowerCase();
    return (
        t.includes('确认邮箱') ||
        t.includes('继续') ||
        t.includes('下一步') ||
        t.includes('confirm') ||
        t.includes('continue') ||
        t.includes('next')
    );
});
if (!btn) return 'no-button';
btn.focus();
btn.click();
return 'clicked';
}"""
        )
        if clicked in {"clicked", "no-button"}:
            log_fn("Submitted Grok verification code")
            _safe_wait(page, 1500)
            return clean_code
        _safe_wait(page, 500)

    raise RuntimeError("Grok verification code was fetched but could not be submitted")


def _fill_profile_and_submit(
    page,
    password: str,
    *,
    timeout: int = 120,
    log_fn: Callable[[str], None] = print,
) -> dict:
    given_name = _rand_name()
    family_name = _rand_name()
    deadline = time.time() + timeout
    form_filled_once = False
    wait_cf_since = None
    last_cf_retry_at = 0.0

    while time.time() < deadline:
        if not form_filled_once:
            filled = page.evaluate(
                r"""(profile) => {
const givenName = profile[0];
const familyName = profile[1];
const password = profile[2];
function isVisible(node) {
    if (!node) return false;
    const style = window.getComputedStyle(node);
    if (style.display === 'none' || style.visibility === 'hidden' || style.opacity === '0') return false;
    const rect = node.getBoundingClientRect();
    return rect.width > 0 && rect.height > 0;
}
function pickInput(selector) {
    return Array.from(document.querySelectorAll(selector)).find((node) => {
        return isVisible(node) && !node.disabled && !node.readOnly;
    }) || null;
}
function setInputValue(input, value) {
    if (!input) return false;
    input.focus();
    input.click();
    const nativeSetter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value')?.set;
    const tracker = input._valueTracker;
    if (tracker) tracker.setValue('');
    if (nativeSetter) nativeSetter.call(input, value);
    else input.value = value;
    input.dispatchEvent(new InputEvent('beforeinput', { bubbles: true, data: value, inputType: 'insertText' }));
    input.dispatchEvent(new InputEvent('input', { bubbles: true, data: value, inputType: 'insertText' }));
    input.dispatchEvent(new Event('change', { bubbles: true }));
    input.blur();
    return String(input.value || '').trim() === String(value || '').trim();
}
const givenInput = pickInput('input[data-testid="givenName"], input[name="givenName"], input[name="given_name"], input[autocomplete="given-name"], input[aria-label*="名"], input[placeholder*="First" i]');
const familyInput = pickInput('input[data-testid="familyName"], input[name="familyName"], input[name="family_name"], input[autocomplete="family-name"], input[aria-label*="姓"], input[placeholder*="Last" i]');
const passwordInput = pickInput('input[data-testid="password"], input[name="password"], input[type="password"], input[autocomplete="new-password"]');
if (!givenInput || !familyInput || !passwordInput) return 'not-ready';
const ok1 = setInputValue(givenInput, givenName);
const ok2 = setInputValue(familyInput, familyName);
const ok3 = setInputValue(passwordInput, password);
if (!ok1 || !ok2 || !ok3) return 'fill-failed';
const cfInput = document.querySelector('input[name="cf-turnstile-response"]');
const cfPresent = !!cfInput
    || !!document.querySelector('iframe[src*="turnstile"], div.cf-turnstile, [data-sitekey], script[src*="turnstile"]');
if (cfPresent) {
    const token = String((cfInput && cfInput.value) || '').trim();
    if (token.length < 80) return 'wait-cloudflare:' + token.length;
}
const buttons = Array.from(document.querySelectorAll('button[type="submit"], button, [role="button"], input[type="submit"]')).filter((node) => {
    return isVisible(node) && !node.disabled && node.getAttribute('aria-disabled') !== 'true';
});
const submitBtn = buttons.find((node) => {
    const t = (node.innerText || node.textContent || '').replace(/\s+/g, '').toLowerCase();
    return (
        t.includes('完成注册') ||
        t.includes('创建账户') ||
        t.includes('completesignup') ||
        t.includes('completeyoursignup') ||
        t.includes('signup') ||
        t.includes('sign up') ||
        t.includes('createaccount')
    );
});
if (submitBtn) return 'ready-to-submit';
return 'filled-no-submit';
}""",
                [given_name, family_name, password],
            )

            if isinstance(filled, str) and filled.startswith("wait-cloudflare"):
                form_filled_once = True
                now = time.time()
                if wait_cf_since is None:
                    wait_cf_since = now
                if now - wait_cf_since >= 3 and now - last_cf_retry_at >= 8:
                    _reuse_turnstile_token(page, log_fn)
                    last_cf_retry_at = now
                _safe_wait(page, 800)
                continue
            if filled in {"ready-to-submit", "filled-no-submit"}:
                form_filled_once = True
            elif filled == "fill-failed":
                log_fn("Grok profile inputs were visible but fill failed; retrying")
                _safe_wait(page, 500)
                continue
            elif filled == "not-ready":
                _safe_wait(page, 500)
                continue

        submit_state = page.evaluate(
            r"""() => {
function isVisible(node) {
    if (!node) return false;
    const style = window.getComputedStyle(node);
    if (style.display === 'none' || style.visibility === 'hidden' || style.opacity === '0') return false;
    const rect = node.getBoundingClientRect();
    return rect.width > 0 && rect.height > 0;
}
const cfInput = document.querySelector('input[name="cf-turnstile-response"]');
const cfPresent = !!cfInput
    || !!document.querySelector('iframe[src*="turnstile"], div.cf-turnstile, [data-sitekey], script[src*="turnstile"]');
if (cfPresent) {
    const token = String((cfInput && cfInput.value) || '').trim();
    if (token.length < 80) return 'wait-cloudflare:' + token.length;
}
function buttonText(node) {
    return [
        node.innerText,
        node.textContent,
        node.getAttribute('value'),
        node.getAttribute('aria-label'),
        node.getAttribute('title'),
    ].filter(Boolean).join(' ').replace(/\s+/g, ' ').trim();
}
const buttons = Array.from(document.querySelectorAll('button[type="submit"], button, [role="button"], input[type="submit"]')).filter((node) => {
    return isVisible(node) && !node.disabled && node.getAttribute('aria-disabled') !== 'true';
});
const submitBtn = buttons.find((node) => {
    const t = buttonText(node).replace(/\s+/g, '').toLowerCase();
    return (
        t.includes('完成注册') ||
        t.includes('创建账户') ||
        t.includes('completesignup') ||
        t.includes('completeyoursignup') ||
        t.includes('signup') ||
        t.includes('sign up') ||
        t.includes('createaccount')
    );
});
if (!submitBtn) {
    const visibleTexts = buttons.map(buttonText).filter(Boolean).slice(0, 8).join(' | ');
    return 'no-submit-button:' + visibleTexts;
}
submitBtn.focus();
submitBtn.scrollIntoView({ block: 'center', inline: 'center' });
const rect = submitBtn.getBoundingClientRect();
return {
    state: 'submit-target',
    text: buttonText(submitBtn),
    x: rect.left + rect.width / 2,
    y: rect.top + rect.height / 2,
};
}"""
        )

        if isinstance(submit_state, dict) and submit_state.get("state") == "submit-target":
            if _mouse_click_target(page, submit_state, log_fn=log_fn, label="Grok profile submit"):
                log_fn(f"Submitted Grok profile: {given_name} {family_name}")
                return {
                    "given_name": given_name,
                    "family_name": family_name,
                    "password": password,
                }
            submit_state = "mouse-click-failed"

        if isinstance(submit_state, str) and submit_state.startswith("wait-cloudflare"):
            now = time.time()
            if wait_cf_since is None:
                wait_cf_since = now
            if now - wait_cf_since >= 3 and now - last_cf_retry_at >= 8:
                _reuse_turnstile_token(page, log_fn)
                last_cf_retry_at = now
            _safe_wait(page, 800)
            continue

        if submit_state == "submitted":
            log_fn(f"Submitted Grok profile: {given_name} {family_name}")
            return {
                "given_name": given_name,
                "family_name": family_name,
                "password": password,
            }

        wait_cf_since = None
        if isinstance(submit_state, str) and submit_state.startswith("no-submit-button"):
            log_fn(f"Grok profile submit button not ready: {submit_state}")
        _safe_wait(page, 500)

    raise RuntimeError("Grok profile form could not be submitted")


def _retry_final_signup_submit(page, log_fn: Callable[[str], None] = print) -> str:
    try:
        state = page.evaluate(
            r"""() => {
function isVisible(node) {
    if (!node) return false;
    const style = window.getComputedStyle(node);
    if (style.display === 'none' || style.visibility === 'hidden' || style.opacity === '0') return false;
    const rect = node.getBoundingClientRect();
    return rect.width > 0 && rect.height > 0;
}
const titleHit = !!Array.from(document.querySelectorAll('h1,h2,div,span')).find((el) => {
    const t = (el.textContent || '').replace(/\s+/g, '');
    const lower = t.toLowerCase();
    return t.includes('完成注册') || lower.includes('completeyoursignup') || lower.includes('completesignup');
});
if (!titleHit) return 'not-final-page';
const cfInput = document.querySelector('input[name="cf-turnstile-response"]');
const cfPresent = !!cfInput
    || !!document.querySelector('iframe[src*="turnstile"], div.cf-turnstile, [data-sitekey], script[src*="turnstile"]');
if (cfPresent) {
    const token = String((cfInput && cfInput.value) || '').trim();
    if (token.length < 80) return 'final-page-wait-cf:' + token.length;
}
function buttonText(node) {
    return [
        node.innerText,
        node.textContent,
        node.getAttribute('value'),
        node.getAttribute('aria-label'),
        node.getAttribute('title'),
    ].filter(Boolean).join(' ').replace(/\s+/g, ' ').trim();
}
const visibleFinalButtons = Array.from(document.querySelectorAll('button[type="submit"], button, [role="button"], input[type="submit"]')).filter((node) => {
    return isVisible(node);
});
const loadingBtn = visibleFinalButtons.find((node) => {
    const disabled = node.disabled || node.getAttribute('aria-disabled') === 'true';
    const marker = [
        node.className,
        node.getAttribute('aria-label'),
        node.getAttribute('data-testid'),
        node.getAttribute('data-state'),
        node.getAttribute('data-loading'),
    ].filter(Boolean).join(' ').toLowerCase();
    const hasMarker = node.getAttribute('aria-busy') === 'true'
        || marker.includes('loading')
        || marker.includes('spinner')
        || marker.includes('progress')
        || !!node.querySelector('[role="progressbar"], svg');
    return disabled && (hasMarker || (visibleFinalButtons.length === 1 && !buttonText(node)));
});
if (loadingBtn) {
    return 'final-page-loading:' + (buttonText(loadingBtn) || 'spinner');
}
const buttons = visibleFinalButtons.filter((node) => {
    return isVisible(node) && !node.disabled && node.getAttribute('aria-disabled') !== 'true';
});
const submitBtn = buttons.find((node) => {
    const t = buttonText(node).replace(/\s+/g, '').toLowerCase();
    return (
        t.includes('完成注册') ||
        t.includes('创建账户') ||
        t.includes('completesignup') ||
        t.includes('completeyoursignup') ||
        t.includes('signup') ||
        t.includes('sign up') ||
        t.includes('createaccount')
    );
});
if (!submitBtn) {
    const visibleTexts = buttons.map(buttonText).filter(Boolean).slice(0, 8).join(' | ');
    return 'final-page-no-submit:' + visibleTexts;
}
submitBtn.focus();
submitBtn.scrollIntoView({ block: 'center', inline: 'center' });
const rect = submitBtn.getBoundingClientRect();
return {
    state: 'final-page-submit-target',
    text: buttonText(submitBtn),
    x: rect.left + rect.width / 2,
    y: rect.top + rect.height / 2,
};
}"""
        )
    except Exception:
        return ""

    if isinstance(state, dict):
        if state.get("state") == "final-page-submit-target":
            if _mouse_click_target(page, state, log_fn=log_fn, label="Grok final submit"):
                log_fn("Grok final page state: final-page-clicked-submit")
                return "final-page-clicked-submit"
            return "final-page-click-failed"
        return str(state.get("state") or "")

    if isinstance(state, str) and state.startswith("final-page-wait-cf"):
        _reuse_turnstile_token(page, log_fn)
    elif state in {"final-page-clicked-submit"} or (
        isinstance(state, str)
        and (state.startswith("final-page-no-submit") or state.startswith("final-page-loading"))
    ):
        log_fn(f"Grok final page state: {state}")
    return str(state or "")


def _wait_for_cookies(
    page,
    names: list[str],
    timeout: int = 120,
    *,
    log_fn: Callable[[str], None] = print,
    retry_final_submit: bool = False,
) -> dict:
    deadline = time.time() + timeout
    last_retry = 0.0
    last_seen_names: set[str] = set()
    last_final_state = ""
    stalled_state = ""
    stalled_since = None
    stalled_timeout = 25

    while time.time() < deadline:
        try:
            cookies = page.context.cookies()
            found = {}
            for cookie in cookies:
                name = str(cookie.get("name", "")).strip()
                value = str(cookie.get("value", ""))
                if name:
                    last_seen_names.add(name)
                if name in names:
                    found[name] = value
        except Exception:
            found = _get_cookies(page, names)
            last_seen_names.update(found.keys())

        if retry_final_submit:
            now = time.time()
            if now - last_retry >= 2.5:
                final_state = _retry_final_signup_submit(page, log_fn)
                if final_state:
                    last_final_state = final_state
                if final_state.startswith(("final-page-no-submit", "final-page-loading")):
                    if final_state != stalled_state:
                        stalled_state = final_state
                        stalled_since = now
                    elif stalled_since is not None and now - stalled_since >= stalled_timeout:
                        raise RuntimeError(
                            "Grok final signup page stalled "
                            f"for {stalled_timeout}s: {final_state}; "
                            f"seen cookies: {sorted(last_seen_names)}"
                        )
                elif final_state and final_state != "not-final-page":
                    stalled_state = ""
                    stalled_since = None
                last_retry = now

        if all(found.get(n) for n in names):
            return found
        time.sleep(1)

    found = _get_cookies(page, names)
    if retry_final_submit and not all(found.get(n) for n in names):
        raise RuntimeError(
            "Grok sso cookie was not received; "
            f"last final page state: {last_final_state or 'unknown'}; "
            f"seen cookies: {sorted(last_seen_names)}"
        )
    return found


class GrokBrowserRegister:
    def __init__(
        self,
        *,
        headless: bool,
        proxy: Optional[str] = None,
        otp_callback: Optional[Callable[[], str]] = None,
        log_fn: Callable[[str], None] = print,
    ):
        self.headless = headless
        self.proxy = proxy
        self.otp_callback = otp_callback
        self.log = log_fn

    def run(self, email: str, password: str) -> dict:
        if not email:
            raise RuntimeError("Grok browser registration requires an email address")

        proxy = _build_proxy_config(self.proxy)
        launch_opts = {"headless": self.headless}
        if proxy:
            launch_opts["proxy"] = proxy

        with Camoufox(**launch_opts) as browser:
            page = browser.new_page()
            try:
                page.add_init_script(MOUSE_EVENT_PATCH)
            except Exception:
                pass

            self.log("Opening Grok sign-up page")
            page.goto(SIGNUP_URL, wait_until="domcontentloaded", timeout=30000)
            try:
                page.wait_for_load_state("domcontentloaded", timeout=15000)
            except Exception:
                pass
            _safe_wait(page, 1500)

            _click_email_signup_button(page, timeout=10, log_fn=self.log)
            _submit_email(page, email, log_fn=self.log)

            if not self.otp_callback:
                raise RuntimeError("Grok browser registration requires otp_callback")
            self.log("Waiting for Grok verification code")
            code = self.otp_callback()
            if not code:
                raise RuntimeError("Grok verification code was not received")
            _submit_otp(page, code, log_fn=self.log)

            existing = _get_cookies(page, ["sso"])
            profile = {"password": password}
            if not existing.get("sso"):
                profile = _fill_profile_and_submit(page, password, log_fn=self.log)

            self.log("Waiting for Grok sso cookie")
            cookies = _wait_for_cookies(
                page,
                ["sso"],
                timeout=120,
                log_fn=self.log,
                retry_final_submit=True,
            )
            sso = cookies.get("sso", "")
            if not sso:
                raise RuntimeError("Grok sso cookie was not received")
            sso_rw = _get_cookies(page, ["sso-rw"]).get("sso-rw", "")
            self.log(f"Grok registration succeeded: {email}")
            return {
                "email": email,
                "password": profile.get("password", password),
                "given_name": profile.get("given_name", ""),
                "family_name": profile.get("family_name", ""),
                "sso": sso,
                "sso_rw": sso_rw,
            }
