from __future__ import annotations

import json
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from core.base_platform import Account, RegisterConfig
from core.registry import get, load_all, list_platforms
from platforms.github import account_status as github_status
from platforms.github.account_status import GithubAccountStatusClient, extract_session_cookie, has_key_session_cookie
from platforms.github.arkose.manual import ManualArkoseStrategy, detect_arkose_frame, detect_otp_page
from platforms.github.browser_register import (
    blur_active_field,
    click_create_account,
    collect_cookies,
    collect_suggested_usernames,
    _confirm_session_via_cookies,
    detect_email_rejected,
    human_type,
    collect_otp_inputs,
    detect_post_signup_login_page,
    submit_otp,
)
from platforms.github.errors import GithubCaptchaTimeout, TemporaryUpstreamError
from platforms.github.plugin import GithubPlatform, generate_github_password, generate_github_username


class FakeLocator:
    def __init__(self, *, visible=True, enabled=True, text="", page=None):
        self.visible = visible
        self.enabled = enabled
        self.text = text
        self.page = page
        self.actions = []

    def count(self):
        return 1

    def nth(self, index):
        return self

    @property
    def first(self):
        return self

    def is_visible(self):
        return self.visible

    def is_enabled(self):
        return self.enabled

    def click(self, timeout=0):
        self.actions.append(("click", timeout))

    def fill(self, value):
        self.actions.append(("fill", value))

    def press(self, key):
        self.actions.append(("press", key))

    def press_sequentially(self, text, delay=0):
        self.actions.append(("type", text, delay))

    def inner_text(self, timeout=0):
        return self.text

    def locator(self, selector):
        # Support form-relative lookups used by submit_otp fallback.
        form = getattr(self, "form", None)
        if form is None:
            return _LocatorList([])
        if "ancestor::form" in str(selector):
            return form
        if selector == "button" or str(selector).endswith("button"):
            return _LocatorList(list(getattr(form, "buttons", [])))
        return _LocatorList([])


class FakePage:
    def __init__(self):
        self.buttons = []
        self.frames = []
        self.selectors = {}
        self.url = "https://github.com/signup"
        self._cookies = []
        self.body_text = ""
        self.gotos = []
        self.keyboard = SimpleNamespace(press=lambda key: None)

    def wait_for_timeout(self, ms):
        return None

    def get_by_role(self, role, name=None):
        if role == "button":
            matches = [button for button in self.buttons if name is None or name.search(button.text)]
            return _LocatorList(matches)
        return _LocatorList([])

    def locator(self, selector):
        if selector == "button" or str(selector).startswith("button"):
            return _LocatorList(self.buttons)
        if selector in self.selectors:
            value = self.selectors[selector]
            if isinstance(value, list):
                return _LocatorList(value)
            return value
        return _LocatorList([])

    def query_selector(self, selector):
        value = self.selectors.get(selector)
        if isinstance(value, list):
            return value[0] if value else None
        return value

    def context(self):
        return SimpleNamespace(cookies=lambda: list(self._cookies))

    def goto(self, url, **kwargs):
        self.gotos.append(url)
        self.url = url


class _LocatorList:
    def __init__(self, items):
        self.items = list(items)

    def count(self):
        return len(self.items)

    def nth(self, index):
        return self.items[index]

    @property
    def first(self):
        return self.items[0] if self.items else FakeLocator(visible=False)


class FakeResponse:
    def __init__(self, status_code: int, content: bytes, url: str = "https://github.com/settings/profile"):
        self.status_code = status_code
        self.content = content
        self.url = url
        self.closed = False

    def close(self):
        self.closed = True


class FakeSession:
    def __init__(self, response=None, error=None):
        self.response = response
        self.error = error
        self.cookies = MagicMock()
        self.proxies = {}
        self.calls = []

    def get(self, url, **kwargs):
        self.calls.append({"url": url, **kwargs})
        if self.error:
            raise self.error
        return self.response


def test_github_plugin_is_discovered_and_declares_phase1_capabilities():
    load_all()
    platform_cls = get("github")
    assert platform_cls.name == "github"
    assert platform_cls.supported_identity_modes == ["mailbox"]
    assert platform_cls.supported_executors == ["headed", "headless"]
    assert platform_cls(config=RegisterConfig(executor_type="headed")).build_protocol_mailbox_adapter() is None

    platforms = {item["name"]: item for item in list_platforms()}
    assert "github" in platforms
    assert platforms["github"]["supported_executors"] == ["headed", "headless"]
    assert platforms["github"]["supported_identity_modes"] == ["mailbox"]


def test_github_adapter_otp_and_result_mapping():
    platform = GithubPlatform(config=RegisterConfig(executor_type="headed"))
    adapter = platform.build_browser_registration_adapter()
    assert adapter.otp_spec is not None
    assert adapter.otp_spec.keyword == "GitHub"
    assert adapter.otp_spec.timeout == 180
    assert adapter.otp_spec.code_pattern == r"\b(\d{6,8})\b"
    assert adapter.use_captcha_for_mailbox is False

    ctx = SimpleNamespace(password="Gh1!secretpass", extra={})
    result = adapter.result_mapper(
        ctx,
        {
            "email": "user@example.com",
            "password": "ignored",
            "username": "swiftotter1234",
            "session_cookie": "sess-1",
            "cookies": [{"name": "user_session", "value": "sess-1", "domain": ".github.com", "path": "/"}],
            "cookie_names": ["user_session"],
            "browser_backend": "camoufox",
            "arkose_stats": {"mode": "manual"},
            "account_overview": {"username": "swiftotter1234"},
        },
    )
    assert result.email == "user@example.com"
    assert result.password == "Gh1!secretpass"
    assert result.token == ""
    assert result.extra["username"] == "swiftotter1234"
    assert result.extra["session_cookie"] == "sess-1"
    assert json.loads(result.extra["cookies"])[0]["name"] == "user_session"




def test_password_and_username_generators():
    password = generate_github_password()
    assert len(password) >= 12
    assert any(ch.islower() for ch in password)
    assert any(ch.isupper() for ch in password)
    assert any(ch.isdigit() for ch in password)
    username = generate_github_username()
    assert username.isalnum()
    assert any(ch.isdigit() for ch in username)


def test_click_create_account_is_exact_match_only():
    page = FakePage()
    google = FakeLocator(text="Continue with Google")
    create = FakeLocator(text="Create account")
    page.buttons = [google, create]
    assert click_create_account(page) is True
    assert create.actions
    assert not google.actions


def test_email_rejection_requires_password_reset_link():
    empty = SimpleNamespace(
        locator=lambda selector: _LocList([]),
        query_selector=lambda selector: None,
    )
    assert detect_email_rejected(empty) is False


class _Loc:
    def __init__(self, *, visible=True, text="", children=None, href=""):
        self.visible = visible
        self.text = text
        self.children = children or []
        self.href = href
        self.actions = []

    def count(self):
        return 1

    def nth(self, index):
        return self

    @property
    def first(self):
        return self

    def is_visible(self):
        return self.visible

    def inner_text(self, timeout=0):
        return self.text

    def click(self, timeout=0, position=None):
        self.actions.append(("click", position))

    def locator(self, selector):
        if selector == "span":
            return _LocList(self.children)
        return _LocList([])


class _LocList:
    def __init__(self, items):
        self.items = list(items)

    def count(self):
        return len(self.items)

    def nth(self, index):
        return self.items[index]

    @property
    def first(self):
        return self.items[0] if self.items else _Loc(visible=False)


def test_detect_email_rejected_via_password_reset_link():
    reset = _Loc(visible=True, href="/password_reset")
    page = SimpleNamespace(
        locator=lambda selector: _LocList([reset]) if "password_reset" in selector else _LocList([]),
        query_selector=lambda selector: reset if "password_reset" in selector else None,
    )
    assert detect_email_rejected(page) is True


def test_collect_suggested_usernames_returns_one_or_empty():
    spans = [_Loc(text="alpha-bot"), _Loc(text="alpha-bot-1"), _Loc(text="not valid!")]
    container = _Loc(visible=True, children=spans)
    page = SimpleNamespace(
        locator=lambda selector: _LocList([container]) if "js-suggested-usernames-container" in selector else _LocList([]),
    )
    picked = collect_suggested_usernames(page, current="alpha-bot")
    assert picked in {"alpha-bot", "alpha-bot-1"}

    empty_page = SimpleNamespace(locator=lambda selector: _LocList([]))
    assert collect_suggested_usernames(empty_page) == ""


def test_blur_active_field_clicks_body():
    body = _Loc(visible=True)
    page = SimpleNamespace(
        locator=lambda selector: _LocList([body]) if selector == "body" else _LocList([]),
        mouse=SimpleNamespace(click=lambda x, y: None),
        keyboard=SimpleNamespace(press=lambda key: None),
    )
    blur_active_field(page)
    assert body.actions


def test_manual_arkose_requires_headed_and_detects_otp():
    strategy = ManualArkoseStrategy(timeout_seconds=1)
    page = SimpleNamespace(frames=[], query_selector=lambda selector: None, locator=lambda selector: SimpleNamespace(inner_text=lambda timeout=0: "Enter the code"), content=lambda: "Enter the code")
    # no arkose frames, otp text present
    result = strategy.solve(page, log_fn=lambda m: None, executor_type="headed")
    assert result.status == "solved"

    with pytest.raises(Exception):
        strategy.solve(page, log_fn=lambda m: None, executor_type="headless")


def test_detect_arkose_frame_from_frame_url():
    page = SimpleNamespace(frames=[SimpleNamespace(url="https://octocaptcha.com/challenge", name="")], query_selector=lambda selector: None)
    assert detect_arkose_frame(page) is True
    page = SimpleNamespace(frames=[], query_selector=lambda selector: None)
    assert detect_arkose_frame(page) is False


def test_has_key_session_cookie_and_extract():
    cookies = [
        {"name": "_gh_sess", "value": "a"},
        {"name": "user_session", "value": "b"},
    ]
    assert has_key_session_cookie(cookies)
    assert extract_session_cookie(cookies) == "b"


def test_status_client_valid_invalid_unknown():
    valid_html = b'<html><form><input name="login" value="octocat"><input name="user[email]" value="a@b.com"></form></html>'
    session = FakeSession(FakeResponse(200, valid_html, "https://github.com/settings/profile"))
    client = GithubAccountStatusClient(session=session)
    check = client.check([{"name": "user_session", "value": "sess", "domain": ".github.com"}])
    assert check.status == "valid"
    assert check.username == "octocat"

    session = FakeSession(FakeResponse(200, b"Sign in to GitHub", "https://github.com/login"))
    client = GithubAccountStatusClient(session=session)
    check = client.check([{"name": "user_session", "value": "sess", "domain": ".github.com"}])
    assert check.status == "invalid"

    session = FakeSession(error=RuntimeError("boom"))
    client = GithubAccountStatusClient(session=session)
    check = client.check([{"name": "user_session", "value": "sess", "domain": ".github.com"}])
    assert check.status == "unknown"
    assert check.error_code == "network_error"


def test_check_valid_raises_on_unknown(monkeypatch):
    platform = GithubPlatform(config=RegisterConfig(executor_type="headed"))

    class DummyClient:
        def __init__(self, **kwargs):
            pass

        def check(self, cookies):
            return github_status.WebCheck("unknown", error_code="network_error")

    monkeypatch.setattr("platforms.github.plugin.GithubAccountStatusClient", DummyClient)
    account = Account(platform="github", email="a@b.com", password="x", extra={"cookies": "[]"})
    with pytest.raises(TemporaryUpstreamError):
        platform.check_valid(account)


def test_human_type_uses_press_sequentially():
    locator = FakeLocator()
    human_type(locator, "hello")
    assert ("type", "hello", 35) in locator.actions


def test_submit_otp_fills_multi_box_inputs_in_order():
    page = FakePage()
    form_button = FakeLocator(page=page, text="Continue")
    form = SimpleNamespace(
        buttons=[form_button],
        locator=lambda selector: _LocatorList([form_button]) if "button" in str(selector) else _LocatorList([]),
    )
    boxes = [FakeLocator(page=page) for _ in range(6)]
    for box in boxes:
        box.form = form
    page.selectors['input[name="launch_code[]"]'] = boxes
    # Stay on OTP page so form button is used after fill.
    assert submit_otp(page, "123456", lambda m: None) is True
    for index, box in enumerate(boxes):
        assert any(action[0] == "type" and action[1] == str(index + 1) for action in box.actions)
    assert any(action[0] == "click" for action in form_button.actions)


def test_submit_otp_rejects_count_mismatch():
    page = FakePage()
    boxes = [FakeLocator(page=page) for _ in range(4)]
    page.selectors['input[id^="launch-code"]'] = boxes
    assert submit_otp(page, "123456", lambda m: None) is False


def test_submit_otp_skips_enter_when_account_created_notice_shown():
    page = FakePage()
    boxes = [FakeLocator(page=page) for _ in range(6)]
    page.selectors['input[name="launch_code[]"]'] = boxes

    # After digits are typed, simulate success notice without /login URL.
    def typed(locator, value, delay_ms=35):
        human_type(locator, value, delay_ms=delay_ms)
        if value == "6":
            page.url = "https://github.com/session"
            page.selectors = {}  # OTP boxes gone
            page.body_text = "Your account was created successfully! Please sign in to continue."

    import platforms.github.browser_register as br
    old_type = br.human_type
    old_text = br._page_text
    br.human_type = typed
    br._page_text = lambda p: getattr(p, "body_text", "") or ""
    try:
        logs = []
        assert submit_otp(page, "123456", logs.append) is True
        assert any("account created successfully" in msg.lower() for msg in logs)
        assert not any(action[0] == "press" and action[1] == "Enter" for action in boxes[-1].actions)
    finally:
        br.human_type = old_type
        br._page_text = old_text


def test_detect_post_signup_success_by_notice_without_login_url():
    page = FakePage()
    page.url = "https://github.com/session"
    page.body_text = "Your account was created successfully! Please sign in to continue."
    import platforms.github.browser_register as br
    old = br._page_text
    br._page_text = lambda p: page.body_text
    try:
        assert detect_post_signup_login_page(page) is True
        page.body_text = "Enter the launch code"
        page.url = "https://github.com/signup"
        assert detect_post_signup_login_page(page) is False
    finally:
        br._page_text = old


def test_collect_otp_inputs_returns_visible_boxes():
    page = FakePage()
    boxes = [FakeLocator(page=page, visible=True), FakeLocator(page=page, visible=False), FakeLocator(page=page, visible=True)]
    page.selectors['input[type="number"]'] = boxes
    inputs, selector = collect_otp_inputs(page)
    assert selector == 'input[type="number"]'
    assert len(inputs) == 2



def test_headless_requires_vision_providers():
    platform = GithubPlatform(config=RegisterConfig(executor_type="headless"))
    adapter = platform.build_browser_registration_adapter()
    ctx = SimpleNamespace(executor_type="headless", extra={}, log=lambda m: None)
    # no vision providers configured in test env
    from core.base_vision import list_enabled_vision_providers
    # preflight should fail when no providers
    import platforms.github.plugin as plugin_mod

    def empty_providers(extra=None):
        return []

    original = None
    try:
        import core.base_vision as bv
        original = bv.list_enabled_vision_providers
        bv.list_enabled_vision_providers = empty_providers
        with pytest.raises(RuntimeError, match="Vision provider"):
            adapter.preflight(ctx)
    finally:
        if original is not None:
            import core.base_vision as bv
            bv.list_enabled_vision_providers = original


def test_browser_register_uses_vision_strategy_when_providers_present():
    from platforms.github.browser_register import GithubBrowserRegister
    from platforms.github.arkose.vision_voting import VisionVotingArkoseStrategy

    class DummyProvider:
        provider_key = "v1"
        priority = 1
        timeout = 5

        def answer_images(self, **kwargs):
            return {"answer": 1, "raw": "ANSWER=1", "error": ""}

    worker = GithubBrowserRegister(
        headless=True,
        executor_type="headless",
        prefer_vision=True,
        vision_providers=[DummyProvider()],
        log_fn=lambda m: None,
    )
    strategy = worker._resolve_arkose_strategy()
    assert isinstance(strategy, VisionVotingArkoseStrategy)


def test_browser_register_headless_without_vision_fails():
    from platforms.github.browser_register import GithubBrowserRegister
    from platforms.github.errors import GithubCaptchaFailed

    worker = GithubBrowserRegister(
        headless=True,
        executor_type="headless",
        prefer_vision=True,
        vision_providers=[],
        log_fn=lambda m: None,
    )
    # force no auto-load
    worker.prefer_vision = False
    with pytest.raises(GithubCaptchaFailed):
        worker._resolve_arkose_strategy()
