"""GitHub browser registration flow (phase-1 semi-auto)."""
from __future__ import annotations

import json
import re
import secrets
import string
import time
from typing import Any, Callable, Optional
from urllib.parse import urlparse

from platforms.github.account_status import KEY_COOKIE_NAMES, extract_session_cookie, has_key_session_cookie
from platforms.github.arkose.manual import ManualArkoseStrategy, detect_arkose_frame, detect_otp_page
from platforms.github.arkose.vision_voting import VisionVotingArkoseStrategy
from platforms.github.errors import GithubCaptchaVariantSkipped
from platforms.github.errors import (
    GithubCaptchaFailed,
    GithubCaptchaNotLoaded,
    GithubCaptchaTimeout,
    GithubEmailRejected,
    GithubError,
    GithubNetworkError,
    GithubOtpTimeout,
    GithubSessionMissing,
    GithubUsernameExhausted,
)
from platforms.github.plugin import generate_github_password, generate_github_username

SIGNUP_URL = "https://github.com/signup"
HOME_URL = "https://github.com/"
SETTINGS_URL = "https://github.com/settings/profile"
MAX_CREATE_CLICKS = 4
MAX_SESSION_ATTEMPTS = 8
DEFAULT_COUNTRY = "United States of America"

EMAIL_SELECTORS = [
    "input#email",
    'input[name="user[email]"]',
    'input[name="email"]',
    'input[type="email"]',
    'input[autocomplete="email"]',
]
PASSWORD_SELECTORS = [
    "input#password",
    'input[name="user[password]"]',
    'input[name="password"]',
    'input[type="password"]',
]
USERNAME_SELECTORS = [
    "input#login",
    'input[name="user[login]"]',
    'input[name="login"]',
    'input[autocomplete="username"]',
]

OTP_SELECTORS = [
    'input[name="launch_code[]"]',
    'input[id^="launch-code"]',
    'input[type="number"]',
]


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


def _page_text(page) -> str:
    try:
        return str(page.locator("body").inner_text(timeout=1500) or "")
    except Exception:
        try:
            return str(page.content() or "")
        except Exception:
            return ""


def _first_visible_selector(page, selectors: list[str]):
    for selector in selectors:
        try:
            locator = page.locator(selector)
            count = locator.count()
        except Exception:
            continue
        for index in range(count):
            candidate = locator.nth(index)
            try:
                if candidate.is_visible():
                    return candidate, selector
            except Exception:
                continue
        try:
            handle = page.query_selector(selector)
            if handle:
                return page.locator(selector).first, selector
        except Exception:
            continue
    return None, ""


def human_type(locator, value: str, *, delay_ms: int = 35) -> None:
    text = str(value or "")
    try:
        locator.click(timeout=3000)
    except Exception:
        pass
    try:
        locator.fill("")
    except Exception:
        try:
            locator.press("Control+A")
            locator.press("Backspace")
        except Exception:
            pass
    # Prefer real keyboard events for React controlled inputs.
    try:
        locator.press_sequentially(text, delay=delay_ms)
        return
    except Exception:
        pass
    try:
        page = locator.page
        page.keyboard.type(text, delay=delay_ms)
        return
    except Exception:
        pass
    locator.fill(text)


def fill_first_input(page, selectors: list[str], value: str) -> str:
    locator, selector = _first_visible_selector(page, selectors)
    if not locator:
        raise RuntimeError(f"input not found for selectors={selectors}")
    human_type(locator, value)
    return selector


def click_create_account(page) -> bool:
    """Click only the exact Create account button (never Google/Apple continue)."""
    try:
        exact = page.get_by_role("button", name=re.compile(r"^Create account$"))
        if exact.count() > 0:
            for index in range(exact.count()):
                button = exact.nth(index)
                try:
                    if button.is_visible() and button.is_enabled():
                        button.click(timeout=3000)
                        return True
                except Exception:
                    continue
    except Exception:
        pass

    try:
        buttons = page.locator("button")
        count = buttons.count()
    except Exception:
        count = 0
    for index in range(count):
        button = buttons.nth(index)
        try:
            text = (button.inner_text(timeout=500) or "").strip()
        except Exception:
            continue
        if text != "Create account":
            continue
        try:
            if button.is_visible() and button.is_enabled():
                button.click(timeout=3000)
                return True
        except Exception:
            continue
    return False


def select_country(page, country: str = DEFAULT_COUNTRY) -> bool:
    target = str(country or DEFAULT_COUNTRY)
    # GitHub country is a custom combobox/listbox.
    triggers = [
        'button[aria-haspopup="listbox"]',
        'button[aria-controls*="listbox"]',
        '[role="combobox"]',
        "button#country",
        'button:has-text("Select country")',
        'button:has-text("Country/Region")',
    ]
    opened = False
    for selector in triggers:
        try:
            locator = page.locator(selector)
            if locator.count() <= 0:
                continue
            candidate = locator.first
            if not candidate.is_visible():
                continue
            candidate.click(timeout=3000)
            opened = True
            break
        except Exception:
            continue
    if not opened:
        return False

    _safe_wait(page, 400)
    option_patterns = [
        f'[role="option"]:has-text("{target}")',
        f'li:has-text("{target}")',
        f'[id^="item-"]:has-text("{target}")',
        f'text="{target}"',
    ]
    for selector in option_patterns:
        try:
            option = page.locator(selector).first
            if option.count() <= 0:
                continue
            option.click(timeout=3000)
            return True
        except Exception:
            continue

    # Fallback: type into listbox search if present.
    try:
        search = page.locator('input[role="combobox"], input[aria-label*="country" i], input[type="search"]').first
        if search.count() > 0 and search.is_visible():
            human_type(search, target)
            _safe_wait(page, 300)
            page.keyboard.press("Enter")
            return True
    except Exception:
        pass
    return False


def detect_email_rejected(page) -> bool:
    """Email is already registered when GitHub shows a password-reset link."""
    selectors = (
        'a[href="/password_reset"]',
        'a[href*="/password_reset"]',
        'a[href*="password_reset"]',
    )
    for selector in selectors:
        try:
            locator = page.locator(selector)
            count = locator.count()
        except Exception:
            continue
        for index in range(count):
            try:
                candidate = locator.nth(index)
                if candidate.is_visible():
                    return True
            except Exception:
                continue
        try:
            if page.query_selector(selector):
                return True
        except Exception:
            continue
    return False


def collect_suggested_usernames(page, *, current: str = "") -> str:
    """Return one suggested username if GitHub shows suggestions (username taken).

    Empty string means no suggestion container / username not taken.
    """
    suggestions: list[str] = []
    try:
        container = page.locator(".js-suggested-usernames-container")
        if container.count() <= 0:
            return ""
        root = container.first
        spans = root.locator("span")
        count = spans.count()
        for index in range(count):
            try:
                value = str(spans.nth(index).inner_text(timeout=500) or "").strip()
            except Exception:
                continue
            if not value:
                continue
            if re.fullmatch(r"[A-Za-z0-9-]{1,39}", value) and value not in suggestions:
                suggestions.append(value)
    except Exception:
        return ""
    if not suggestions:
        return ""
    choices = [item for item in suggestions if item and item != current] or list(suggestions)
    return secrets.choice(choices)


def blur_active_field(page) -> None:
    """Click outside the username field so GitHub runs async availability checks."""
    for selector in (
        "body",
        "h1",
        'label[for="email"]',
        'label[for="password"]',
        'label[for="login"]',
        "form",
    ):
        try:
            locator = page.locator(selector).first
            if locator.count() > 0:
                locator.click(timeout=1500, position={"x": 4, "y": 4})
                return
        except Exception:
            continue
    try:
        page.mouse.click(8, 8)
    except Exception:
        try:
            page.keyboard.press("Tab")
        except Exception:
            pass


def collect_cookies(page) -> list[dict[str, Any]]:
    try:
        context = getattr(page, "context", None)
        context = context() if callable(context) else context
        cookies = context.cookies() if context is not None else []
    except Exception:
        cookies = []
    result = []
    for item in cookies or []:
        if not isinstance(item, dict):
            continue
        result.append(
            {
                "name": str(item.get("name") or ""),
                "value": str(item.get("value") or ""),
                "domain": str(item.get("domain") or ""),
                "path": str(item.get("path") or "/"),
                "secure": bool(item.get("secure")),
                "httpOnly": bool(item.get("httpOnly")),
                "sameSite": str(item.get("sameSite") or ""),
            }
        )
    return [item for item in result if item["name"]]


def _cookie_is_logged_in_url(url: str) -> bool:
    lowered = str(url or "").lower()
    return "github.com/login" not in lowered and "github.com/session" not in lowered


def _confirm_session_via_cookies(page, log_fn: Callable[[str], None]) -> tuple[list[dict[str, Any]], str]:
    """Cookie-based login confirmation (isolated; not used by current flow).

    Kept for later re-enable once we add post-signup sign-in and cookie capture.
    """
    cookies = collect_cookies(page)
    if not has_key_session_cookie(cookies):
        for url in (HOME_URL, SETTINGS_URL):
            try:
                page.goto(url, wait_until="domcontentloaded", timeout=30000)
                _safe_wait(page, 1200)
            except Exception as exc:
                raise GithubNetworkError(f"Failed to open {url}: {exc}", code="github.network_error") from exc
            cookies = collect_cookies(page)
            if has_key_session_cookie(cookies) and _cookie_is_logged_in_url(page.url):
                break

    if not has_key_session_cookie(cookies):
        raise GithubSessionMissing("GitHub session cookie missing after registration", code="github.session_missing")
    if not _cookie_is_logged_in_url(getattr(page, "url", "")):
        raise GithubSessionMissing("GitHub redirected back to login", code="github.session_missing")

    session_cookie = extract_session_cookie(cookies)
    log_fn("GitHub session established")
    return cookies, session_cookie


def collect_otp_inputs(page, selectors: list[str] | None = None) -> tuple[list[Any], str]:
    """Collect visible OTP inputs in DOM order using selector candidates.

    Does not depend on launch-code-{n} indexes; returns the first selector group
    that yields one or more visible inputs.
    """
    for selector in selectors or OTP_SELECTORS:
        try:
            locator = page.locator(selector)
            count = int(locator.count() or 0)
        except Exception:
            continue
        visible = []
        for index in range(count):
            candidate = locator.nth(index)
            try:
                if candidate.is_visible():
                    visible.append(candidate)
            except Exception:
                continue
        if visible:
            return visible, selector
    return [], ""


def detect_post_signup_login_page(page) -> bool:
    """True when OTP succeeds and account-created notice is shown.

    Real flow may not land on /login; success is detected by page copy such as
    "Your account was created successfully! Please sign in to continue."
    """
    page_text = _page_text(page).lower()
    success_markers = (
        "your account was created successfully",
        "please sign in to continue",
    )
    if any(marker in page_text for marker in success_markers):
        return True

    # Optional fallback: some sessions still land on /login after OTP.
    try:
        url = str(getattr(page, "url", "") or "")
    except Exception:
        url = ""
    try:
        path = (urlparse(url).path or "").lower()
    except Exception:
        path = url.lower()
    return path.startswith("/login") or "/login?" in url.lower() or url.lower().endswith("/login")


def submit_otp(page, code: str, log_fn: Callable[[str], None]) -> bool:
    """Fill multi-box launch code inputs digit-by-digit in order.

    After the last digit, wait for the account-created notice. Only press Enter
    if the page is still on the OTP form.
    """
    value = re.sub(r"\s+", "", str(code or ""))
    if not value:
        return False

    inputs, selector = collect_otp_inputs(page, OTP_SELECTORS)
    if not inputs:
        log_fn("GitHub OTP inputs not found")
        return False
    if len(inputs) != len(value):
        log_fn(
            f"GitHub OTP input count mismatch: boxes={len(inputs)} code_len={len(value)} via {selector}"
        )
        return False

    log_fn(f"Filling GitHub OTP ({len(value)} digits) via {selector}")
    for index, digit in enumerate(value):
        human_type(inputs[index], digit)
        _safe_wait(page, 40)

    # Last digit often auto-submits; success notice may appear without /login URL.
    for _ in range(12):
        _safe_wait(page, 250)
        if detect_post_signup_login_page(page):
            log_fn("OTP accepted: account created successfully notice detected")
            return True
        if not detect_otp_page(page) and not collect_otp_inputs(page, OTP_SELECTORS)[0]:
            log_fn("OTP page left after filling launch code")
            return True

    # No auto-navigation: click the submit button inside the OTP inputs' form.
    if detect_otp_page(page) or collect_otp_inputs(page, OTP_SELECTORS)[0]:
        log_fn("Still on OTP page after fill; clicking form button to submit")
        clicked = False
        try:
            form = inputs[0].locator("xpath=ancestor::form[1]")
            buttons = form.locator("button")
            count = int(buttons.count() or 0)
            for index in range(count):
                button = buttons.nth(index)
                try:
                    if button.is_visible() and button.is_enabled():
                        button.click(timeout=2000)
                        clicked = True
                        break
                except Exception:
                    continue
        except Exception as exc:
            log_fn(f"OTP form button click failed: {exc}")

        if not clicked:
            log_fn("OTP form button not found; falling back to Enter")
            try:
                inputs[-1].press("Enter")
            except Exception:
                try:
                    page.keyboard.press("Enter")
                except Exception:
                    pass

        for _ in range(12):
            _safe_wait(page, 250)
            if detect_post_signup_login_page(page):
                log_fn("OTP accepted after form submit: account created successfully notice detected")
                return True
            if not detect_otp_page(page) and not collect_otp_inputs(page, OTP_SELECTORS)[0]:
                log_fn("OTP page left after form submit")
                return True

    return True


class GithubBrowserRegister:
    def __init__(
        self,
        *,
        headless: bool = False,
        proxy: Optional[str] = None,
        otp_callback: Optional[Callable[[], str]] = None,
        log_fn: Callable[[str], None] = print,
        executor_type: str = "headed",
        keep_open_on_failure: bool = False,
        manual_arkose_timeout: int = 300,
        country: str = DEFAULT_COUNTRY,
        max_session_attempts: int = MAX_SESSION_ATTEMPTS,
        prefer_vision: bool = True,
        vision_providers: list[Any] | None = None,
    ):
        self.headless = bool(headless)
        self.proxy = proxy
        self.otp_callback = otp_callback
        self.log = log_fn
        self.executor_type = str(executor_type or ("headless" if headless else "headed"))
        self.keep_open_on_failure = bool(keep_open_on_failure)
        self.manual_arkose_timeout = max(int(manual_arkose_timeout or 300), 1)
        self.country = country or DEFAULT_COUNTRY
        self.max_session_attempts = max(int(max_session_attempts or 1), 1)
        self.prefer_vision = bool(prefer_vision)
        self._vision_providers = list(vision_providers or [])
        self.manual_strategy = ManualArkoseStrategy(timeout_seconds=self.manual_arkose_timeout)
        self.arkose_strategy = self.manual_strategy

    def _resolve_arkose_strategy(self):
        providers = list(self._vision_providers)
        if self.prefer_vision and not providers:
            try:
                from core.base_vision import list_enabled_vision_providers

                providers = list_enabled_vision_providers()
            except Exception as exc:
                self.log(f"Vision provider load failed: {exc}")
                providers = []
        self._vision_providers = providers

        if providers:
            self.log(f"Using vision Arkose strategy with {len(providers)} provider(s)")
            return VisionVotingArkoseStrategy(vision_providers=providers)
        if self.executor_type == "headless" or self.headless:
            raise GithubCaptchaFailed(
                "GitHub headless registration requires configured Vision providers",
                code="github.captcha_failed",
            )
        self.log("Using manual Arkose strategy")
        return self.manual_strategy

    def run(self, email: str, password: str = "") -> dict:
        email = str(email or "").strip()
        if not email:
            raise ValueError("GitHub registration requires email")
        password = str(password or "").strip() or generate_github_password()
        self.arkose_strategy = self._resolve_arkose_strategy()

        last_error: Exception | None = None
        for attempt in range(1, self.max_session_attempts + 1):
            self.log(f"GitHub browser session {attempt}/{self.max_session_attempts}")
            try:
                return self._run_once(email=email, password=password)
            except (GithubEmailRejected, GithubUsernameExhausted, GithubOtpTimeout) as exc:
                raise
            except GithubError as exc:
                last_error = exc
                self.log(f"GitHub session failed ({exc.code}): {exc}")
                if not getattr(exc, "retryable", False):
                    raise
            except Exception as exc:
                last_error = GithubNetworkError(str(exc), code="github.network_error")
                self.log(f"GitHub session failed: {exc}")
        assert last_error is not None
        raise last_error
    
    def _run_once(self, *, email: str, password: str) -> dict:
        from camoufox.sync_api import Camoufox

        launch_options: dict[str, Any] = {
            "headless": bool(self.headless or self.executor_type == "headless"),
        }
        proxy = _build_proxy_config(self.proxy)
        if proxy:
            launch_options["proxy"] = proxy

        browser = None
        page = None
        try:
            browser = Camoufox(**launch_options)
            browser_cm = browser.__enter__()
            page = browser_cm.new_page()
            try:
                page.set_extra_http_headers({"Accept-Language": "en-US,en;q=0.9"})
            except Exception:
                pass

            signup = self._handle_signup_page(
                page,
                email=email,
                password=password,
            )
            username = str(signup.get("username") or "")
            arkose_stats = self._handle_captcha(
                page,
                captcha_seen=bool(signup.get("captcha_seen")),
            )
            account_created = self._handle_otp_page(page)
            if not account_created:
                # Keep cookie confirmer isolated for later; current flow only accepts
                # the explicit account-created success notice.
                raise GithubSessionMissing(
                    "GitHub account-created success notice not detected after OTP",
                    code="github.session_missing",
                )

            # Cookie login confirmation intentionally skipped for now:
            # _confirm_session_via_cookies(page, self.log)
            cookies: list[dict[str, Any]] = []
            session_cookie = ""
            cookie_names: list[str] = []
            self.log("SESSION_ESTABLISHED: registration complete (account created; cookies deferred)")
            return {
                "email": email,
                "password": password,
                "username": username,
                "session_cookie": session_cookie,
                "cookies": cookies,
                "cookie_names": cookie_names,
                "browser_backend": "camoufox",
                "arkose_stats": arkose_stats,
                "account_overview": {
                    "username": username,
                    "remote_email": email,
                    "lifecycle_status": "registered",
                    "plan": "unknown",
                    "auth_state": "account_created_pending_login",
                },
            }
        except Exception:
            if self.keep_open_on_failure and page is not None:
                self.log("Keeping browser open for debugging because keep_browser_on_failure=1")
                _safe_wait(page, 30000)
            raise
        finally:
            if browser is not None:
                try:
                    browser.__exit__(None, None, None)
                except Exception:
                    pass

    def _handle_signup_page(self, page, *, email: str, password: str) -> dict[str, Any]:
        """Open signup form, fill fields, trigger Create account."""
        self.log("PAGE_LOADED: opening GitHub signup")
        page.goto(SIGNUP_URL, wait_until="domcontentloaded", timeout=60000)
        _safe_wait(page, 1500)

        ready = False
        for _ in range(30):
            email_locator, _ = _first_visible_selector(page, EMAIL_SELECTORS)
            password_locator, _ = _first_visible_selector(page, PASSWORD_SELECTORS)
            username_locator, _ = _first_visible_selector(page, USERNAME_SELECTORS)
            if email_locator and password_locator and username_locator:
                ready = True
                break
            _safe_wait(page, 500)
        if not ready:
            raise GithubNetworkError("GitHub signup form not ready", code="github.network_error")

        self.log("FORM_VALID: filling signup form")
        fill_first_input(page, EMAIL_SELECTORS, email)
        fill_first_input(page, PASSWORD_SELECTORS, password)

        username = generate_github_username()
        fill_first_input(page, USERNAME_SELECTORS, username)
        # One shared blur + wait for both email-registered and username suggestions.
        blur_active_field(page)

        suggested = ""
        for _ in range(8):
            _safe_wait(page, 250)
            if detect_email_rejected(page):
                raise GithubEmailRejected(
                    "GitHub email already registered (password_reset link present)",
                    code="github.email_rejected",
                )
            suggested = collect_suggested_usernames(page, current=username)
            if suggested:
                break

        if suggested:
            username = suggested
            self.log(f"Using GitHub suggested username: {username}")
            fill_first_input(page, USERNAME_SELECTORS, username)

        if not select_country(page, self.country):
            self.log("Country combobox not found or not selected; continuing")

        self.log("CAPTCHA_READY: triggering Create account")
        captcha_seen = False
        for click_index in range(1, MAX_CREATE_CLICKS + 1):
            if detect_otp_page(page):
                break
            clicked = click_create_account(page)
            if not clicked:
                self.log(f"Create account click {click_index} skipped (button unavailable)")
            _safe_wait(page, 2000)
            if detect_arkose_frame(page):
                captcha_seen = True
                break
            if detect_otp_page(page):
                break
        else:
            if not detect_otp_page(page) and not detect_arkose_frame(page):
                raise GithubCaptchaNotLoaded(
                    "Arkose and OTP page did not appear after Create account clicks",
                    code="github.captcha_not_loaded",
                )

        return {
            "username": username,
            "captcha_seen": captcha_seen,
        }

    def _handle_captcha(self, page, *, captcha_seen: bool = False) -> dict[str, Any]:
        """Solve Arkose challenge when present."""
        
        strategy_name = type(self.arkose_strategy).__name__
        arkose_stats: dict[str, Any] = {
            "mode": "vision" if "Vision" in strategy_name else "manual",
            "strategy": strategy_name,
            "seen": bool(captcha_seen),
            "vision_providers": [
                str(getattr(provider, "provider_key", provider.__class__.__name__))
                for provider in getattr(self, "_vision_providers", []) or []
            ],
        }
        if not captcha_seen:
            self.log("CAPTCHA_SOLVED: no Arkose challenge detected")
            return arkose_stats

        self.log(f"CAPTCHA_SOLVED: running {arkose_stats['mode']} Arkose strategy")
        result = self.arkose_strategy.solve(
            page,
            log_fn=self.log,
            executor_type=self.executor_type,
        )
        arkose_stats["status"] = result.status
        arkose_stats["message"] = result.message
        arkose_stats["variant"] = result.variant
        arkose_stats["rounds"] = result.rounds
        arkose_stats["selected_answer"] = result.selected_answer
        if result.artifacts:
            arkose_stats["artifacts"] = result.artifacts

        if result.status == "solved":
            return arkose_stats
        if result.status == "retry_session":
            raise GithubCaptchaVariantSkipped(
                result.message or "Arkose variant skipped",
                code=result.error_code or "github.captcha_variant_skipped",
            )
        if result.status == "timeout":
            raise GithubCaptchaTimeout(
                result.message or "Arkose timeout",
                code=result.error_code or "github.captcha_timeout",
            )
        raise GithubCaptchaFailed(
            result.message or "Arkose failed",
            code=result.error_code or "github.captcha_failed",
        )

    def _handle_otp_page(self, page) -> bool:
        """Read launch code from mailbox and submit OTP form."""
        self.log("OTP_REQUESTED: waiting for launch code")
        if not self.otp_callback:
            raise GithubOtpTimeout("GitHub OTP callback is not configured", code="github.otp_timeout")

        code = ""
        try:
            code = str(self.otp_callback() or "").strip()
        except Exception as exc:
            self.log(f"Primary OTP wait failed: {exc}")
        if not code:
            self.log("OTP not found on first wait; polling mailbox once more")
            try:
                code = str(self.otp_callback() or "").strip()
            except Exception as exc:
                raise GithubOtpTimeout(f"GitHub OTP timeout: {exc}", code="github.otp_timeout") from exc
        if not code:
            raise GithubOtpTimeout("GitHub OTP timeout", code="github.otp_timeout")

        for _ in range(30):
            if detect_otp_page(page):
                break
            _safe_wait(page, 500)
        if not submit_otp(page, code, self.log):
            raise GithubOtpTimeout("GitHub OTP input not found", code="github.otp_timeout")
        self.log("OTP_VERIFIED: submitted launch code")
        _safe_wait(page, 2000)
        # Temporary success criterion: account-created notice (cookie login deferred).
        if detect_post_signup_login_page(page):
            self.log("Registration success notice detected after OTP")
            return True
        # submit_otp may have already observed the notice transiently; re-check briefly.
        for _ in range(8):
            if detect_post_signup_login_page(page):
                self.log("Registration success notice detected after OTP")
                return True
            _safe_wait(page, 250)
        return detect_post_signup_login_page(page)
