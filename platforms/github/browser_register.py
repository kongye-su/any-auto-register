"""GitHub browser registration flow (phase-1 semi-auto)."""
from __future__ import annotations

import json
import re
import secrets
import string
import time
from typing import Any, Callable, Optional
from urllib.parse import urlparse

from playwright.sync_api import sync_playwright
from platforms.chromium import Chromium

from platforms.github.account_status import KEY_COOKIE_NAMES, extract_session_cookie, has_key_session_cookie
from platforms.github.errors import (
    GithubEmailRejected,
    GithubError,
    GithubNetworkError,
    GithubOtpTimeout,
    GithubSessionMissing,
)
from platforms.github.plugin import generate_github_password, generate_github_username

SIGNUP_URL = "https://github.com/signup"
LOGIN_URL = "https://github.com/login"
HOME_URL = "https://github.com/"
SETTINGS_URL = "https://github.com/settings/profile"
MAX_CREATE_CLICKS = 4
MAX_SESSION_ATTEMPTS = 3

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

LOGIN_FIELD_SELECTORS = [
    "input#login_field"
]
LOGIN_PASSWORD_SELECTORS = [
    "input#password"
]
SIGN_IN_BUTTON_SELECTORS = [
    "input.js-sign-in-button",
    ".js-sign-in-button"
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
    """Click only the exact Create account submit button.

    Prefer button:has-text("Create account") (GitHub has a few), else find button[type="submit"] only
    visible + enabled buttons whose text is exactly "Create account".
    """

    selector = 'button:has-text("Create account")'
    locator = page.locator(selector)
    count = int(locator.count() or 0)

    if count == 1:
        button = locator.first
        try:
            if button.is_visible() and button.is_enabled():
                button.click(timeout=3000)
                return True
        except Exception:
            pass
    selector = 'button[type="submit"]'
    locator = page.locator(selector)
    count = int(locator.count() or 0)

    for index in range(count):
        button = locator.nth(index)
        try:
            if not (button.is_visible() and button.is_enabled()):
                continue
            text = (button.inner_text(timeout=500) or "").strip()
            if text != "Create account":
                continue
            button.click(timeout=3000)
            return True
        except Exception:
            continue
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
    log_fn("GitHub 登录态已确认")
    return cookies, session_cookie


def _click_sign_in_button(page) -> bool:
    """Click the sign-in submit button (an <input>) on the login form."""
    for selector in SIGN_IN_BUTTON_SELECTORS:
        try:
            locator = page.locator(selector)
            count = int(locator.count() or 0)
        except Exception:
            continue
        for index in range(count):
            button = locator.nth(index)
            try:
                if button.is_visible() and button.is_enabled():
                    button.click(timeout=3000)
                    return True
            except Exception:
                continue
    return False


def login_and_collect_cookies(
    page,
    *,
    email: str,
    password: str,
    log_fn: Callable[[str], None],
) -> tuple[list[dict[str, Any]], str, list[str]]:
    """Sign in with the freshly-created account and capture github.com cookies.

    Opens the login page, fills #login_field with the email and #password with
    the password, clicks the .js-sign-in-button submit input, then returns all
    github.com cookies.
    """
    log_fn("正在打开 GitHub 登录页")
    try:
        page.goto(LOGIN_URL, wait_until="domcontentloaded", timeout=60000)
    except Exception as exc:
        raise GithubNetworkError(f"Failed to open {LOGIN_URL}: {exc}", code="github.network_error") from exc
    _safe_wait(page, 1200)

    ready = False
    for _ in range(30):
        login_locator, _ = _first_visible_selector(page, LOGIN_FIELD_SELECTORS)
        password_locator, _ = _first_visible_selector(page, LOGIN_PASSWORD_SELECTORS)
        if login_locator and password_locator:
            ready = True
            break
        _safe_wait(page, 500)
    if not ready:
        raise GithubNetworkError("GitHub login form not ready", code="github.network_error")

    log_fn("填写 GitHub 登录表单")
    fill_first_input(page, LOGIN_FIELD_SELECTORS, email)
    fill_first_input(page, LOGIN_PASSWORD_SELECTORS, password)

    if not _click_sign_in_button(page):
        raise GithubNetworkError("GitHub sign-in button not found", code="github.network_error")

    # Wait for the login POST to settle and the session cookie to appear.
    cookies: list[dict[str, Any]] = []
    for _ in range(30):
        _safe_wait(page, 500)
        cookies = collect_cookies(page)
        if has_key_session_cookie(cookies) and _cookie_is_logged_in_url(getattr(page, "url", "")):
            break

    # For now, keep whatever github.com cookies we have regardless of a strict
    # session check — just log when the login cookie is not present.
    cookies = collect_cookies(page)
    if not has_key_session_cookie(cookies):
        log_fn("登录后未检测到关键会话 Cookie，仍保存当前全部 Cookie")
    elif not _cookie_is_logged_in_url(getattr(page, "url", "")):
        log_fn("登录后仍停留在登录页，仍保存当前全部 Cookie")

    session_cookie = extract_session_cookie(cookies)
    cookie_names = [item["name"] for item in cookies if item.get("name")]
    log_fn(f"GitHub 登录完成，已捕获 {len(cookies)} 个 Cookie")
    return cookies, session_cookie, cookie_names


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

def detect_otp_page(page: Any) -> bool:
    selectors = [
        'input[name="otp"]',
        'input[autocomplete="one-time-code"]',
        'input[inputmode="numeric"]',
    ]
    for selector in selectors:
        try:
            if page.query_selector(selector):
                return True
        except Exception:
            continue
    text = _page_text(page).lower()
    return any(
        token in text
        for token in ("launch code", "enter the code", "verification code", "one-time code")
    )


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
    return False


def submit_otp(page, code: str, log_fn: Callable[[str], None]) -> bool:
    """Fill multi-box launch code inputs digit-by-digit in order.

    After the last digit, wait for the account-created notice. Only press Enter
    if the page is still on the OTP form.
    """

    inputs, selector = collect_otp_inputs(page, OTP_SELECTORS)
    if not inputs:
        log_fn("未找到 GitHub OTP 输入框")
        return False
    if len(inputs) != len(code):
        log_fn(f"OTP 输入框数量与验证码位数不一致：输入框 {len(inputs)}，验证码 {len(code)}（{selector}）")
        return False

    log_fn(f"正在填写 GitHub OTP（{len(code)} 位，选择器: {selector}）")
    for index, digit in enumerate(code):
        human_type(inputs[index], digit)
        _safe_wait(page, 40)

    # Last digit often auto-submits; success notice may appear without /login URL.
    for _ in range(12):
        _safe_wait(page, 500)
        if detect_post_signup_login_page(page):
            log_fn("OTP 已通过，检测到账号创建成功提示")
            return True
        if not detect_otp_page(page) and not collect_otp_inputs(page, OTP_SELECTORS)[0]:
            log_fn("填写 launch code 后已离开 OTP 页面")
            return True

    # No auto-navigation: click the submit button inside the OTP inputs' form.
    if detect_otp_page(page) or collect_otp_inputs(page, OTP_SELECTORS)[0]:
        log_fn("填写后仍在 OTP 页，点击表单按钮提交")
        try:
            form = inputs[0].locator("xpath=ancestor::form[1]")
            button = form.locator("button").nth(0)
            if button.is_visible() and button.is_enabled():
                button.click(timeout=2000)
                return True
        except Exception as exc:
            log_fn(f"点击 OTP 表单按钮失败: {exc}")
    return False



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
        max_session_attempts: int = MAX_SESSION_ATTEMPTS,
        browser_config: Optional[dict[str, Any]] = None,
    ):
        self.headless = bool(headless)
        self.proxy = proxy
        self.otp_callback = otp_callback
        self.log = log_fn
        self.executor_type = str(executor_type or ("headless" if headless else "headed"))
        self.keep_open_on_failure = bool(keep_open_on_failure)
        self.max_session_attempts = max(int(max_session_attempts or 1), 1)
        self.browser_config = dict(browser_config or {})

    def run(self, email: str, password: str = "") -> dict:
        email = str(email or "").strip()
        if not email:
            raise ValueError("GitHub registration requires email")
        password = str(password or "").strip() or generate_github_password()

        last_error: Exception | None = None
        for attempt in range(1, self.max_session_attempts + 1):
            self.log(f"开始第 {attempt}/{self.max_session_attempts} 次 GitHub 注册会话")
            try:
                return self._run_once(email=email, password=password)
            except (GithubEmailRejected, GithubOtpTimeout) as exc:
                raise
            except GithubError as exc:
                last_error = exc
                self.log(f"GitHub 注册会话失败（{exc.code}）: {exc}")
                if not getattr(exc, "retryable", False):
                    raise
            except Exception as exc:
                last_error = GithubNetworkError(str(exc), code="github.network_error")
                self.log(f"GitHub 注册会话失败: {exc}")
        raise last_error
    
    def _run_once(self, *, email: str, password: str) -> dict:
        launch_options: dict[str, Any] = {
            "headless": bool(self.headless or self.executor_type == "headless"),
        }
        proxy = _build_proxy_config(self.proxy)
        if proxy:
            launch_options["proxy"] = proxy

        with sync_playwright() as playwright:
            chromium = Chromium(self.browser_config)
            context = chromium.launch_persistent_context(playwright, **launch_options)
            page = None
            try:
                page = context.pages[0] if context.pages else context.new_page()
                try:
                    page.set_extra_http_headers({"Accept-Language": "en-US,en;q=0.9"})
                except Exception:
                    pass

                username = self._handle_signup_page(
                    page,
                    email=email,
                    password=password,
                )
                account_created = self._handle_otp_page(page)
                if not account_created:
                    # Keep cookie confirmer isolated for later; current flow only accepts
                    # the explicit account-created success notice.
                    raise GithubSessionMissing(
                        "GitHub account-created success notice not detected after OTP",
                        code="github.session_missing",
                    )

                # Sign in with the freshly-created account and capture cookies.
                cookies, session_cookie, cookie_names = login_and_collect_cookies(
                    page,
                    email=email,
                    password=password,
                    log_fn=self.log,
                )
                logged_in = has_key_session_cookie(cookies)
                self.log("注册完成：账号已创建并登录" if logged_in else "注册完成：账号已创建，但未确认登录态")
                return {
                    "email": email,
                    "password": password,
                    "username": username,
                    "session_cookie": session_cookie,
                    "cookies": cookies,
                    "cookie_names": cookie_names,
                    "browser_backend": "chromium",
                    "account_overview": {
                        "username": username,
                        "remote_email": email,
                        "lifecycle_status": "registered",
                        "plan": "unknown",
                        "auth_state": "logged_in" if logged_in else "account_created_pending_login",
                    },
                }
            except Exception:
                if self.keep_open_on_failure and page is not None:
                    self.log("已开启 keep_browser_on_failure，失败后保留浏览器窗口便于排查")
                    _safe_wait(page, 30000)
                raise
            finally:
                context.close()

    def _handle_signup_page(self, page, *, email: str, password: str) -> str:
        """Open signup form, fill fields, trigger Create account."""
        self.log("正在打开 GitHub 注册页")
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

        self.log("开始填写注册表单")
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
            self.log(f"使用 GitHub 建议用户名: {username}")
            fill_first_input(page, USERNAME_SELECTORS, username)

        self.log("准备点击 Create account 触发验证")
        for click_index in range(1, MAX_CREATE_CLICKS + 1):
            if detect_otp_page(page):
                break
            clicked = click_create_account(page)
            if not clicked:
                self.log(f"第 {click_index} 次点击 Create account 跳过（按钮不可用）")
            _safe_wait(page, 2000)
            if detect_otp_page(page):
                break
        else:
            if not detect_otp_page(page):
                raise GithubOtpTimeout(
                    "OTP page did not appear after Create account clicks",
                    code="github.otp_timeout",
                )

        return username

    def _handle_otp_page(self, page) -> bool:
        """Read launch code from mailbox and submit OTP form."""
        self.log("正在等待邮箱中的 GitHub launch code")
        if not self.otp_callback:
            raise GithubOtpTimeout("GitHub OTP callback is not configured", code="github.otp_timeout")

        code = ""
        try:
            code = str(self.otp_callback() or "").strip()
        except Exception as exc:
            self.log(f"首次等待验证码失败: {exc}")
        if not code:
            self.log("首次未取到验证码，再轮询一次邮箱")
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
        self.log("已提交 launch code")
        _safe_wait(page, 2000)
        # Temporary success criterion: account-created notice (cookie login deferred).
        # submit_otp may have already observed the notice transiently; re-check briefly.
        for _ in range(8):
            if detect_post_signup_login_page(page):
                self.log("检测到账号创建成功提示")
                return True
            _safe_wait(page, 250)
        return False
