from __future__ import annotations

import json
from types import SimpleNamespace
from unittest.mock import ANY, MagicMock, Mock

import pytest

from app.platforms.registration_runner import RegistrationRunner
from app.platforms.platform_env import PlatformEnv
from core.schemas import Account
from platforms import get, list_platforms
from platforms.github import account_status as github_status
from platforms.github.account_status import GithubAccountStatusClient, extract_session_cookie, has_key_session_cookie
from platforms.github.browser_register import (
    detect_otp_page,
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
from platforms.github.errors import TemporaryUpstreamError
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
    platform_cls = get("github")
    assert platform_cls.name == "github"
    assert platform_cls.supported_identity_modes == ["mailbox"]
    assert platform_cls.supported_executors == ["headed", "headless"]
    assert "register_protocol" not in platform_cls.__dict__

    platforms = {item["name"]: item for item in list_platforms()}
    assert "github" in platforms
    assert platforms["github"]["supported_executors"] == ["headed", "headless"]
    assert platforms["github"]["supported_identity_modes"] == ["mailbox"]


@pytest.mark.parametrize("executor", ["headed", "headless"])
@pytest.mark.parametrize("password", ["Gh1!secretpass", None])
@pytest.mark.parametrize("options, keep_open, max_attempts", [
    ({}, False, 8),
    ({"keep_browser_on_failure": True, "github_max_sessions": "3"}, True, 3),
    ({"github_max_sessions": 0}, False, 8),
])
def test_github_browser_registration_preserves_callbacks_password_and_account(
    monkeypatch, executor, password, options, keep_open, max_attempts,
):
    generated = Mock(return_value="generated-password")
    monkeypatch.setattr("platforms.github.plugin.generate_github_password", generated)
    expected_password = password or generated.return_value
    cookies = [{"name": "user_session", "value": "sess-1", "domain": ".github.com", "path": "/"}]
    raw = {
        "email": "registered@example.com", "password": "ignored", "username": "swiftotter1234",
        "cookies": cookies, "cookie_names": ["user_session"], "browser_backend": "camoufox",
        "account_overview": {"username": "swiftotter1234"},
    }
    worker = Mock()
    builder = Mock(return_value=worker)
    monkeypatch.setattr("platforms.github.browser_register.GithubBrowserRegister", builder)
    phone = Mock()
    monkeypatch.setattr("app.providers.provider_factory.build_phone_callbacks", phone)
    captcha = Mock()
    monkeypatch.setattr("app.platforms.registration_env.RegistrationEnv.get_captcha", captcha)
    settings = {"fixture-setting": "fixture-value"}
    monkeypatch.setattr("app.platforms.platform_env.config_store.get_all", lambda: settings)
    mailbox_account = SimpleNamespace(email="user@example.com", external_id="mail-id", extra={})
    mailbox = Mock(provider_key="fixture-mail")
    mailbox.acquire_mailbox.return_value = mailbox_account
    mailbox.get_current_ids.return_value = {"before"}
    mailbox.wait_for_code.return_value = "123456"
    logs = []

    def run(**kwargs):
        assert builder.call_args.kwargs["otp_callback"]() == "123456"
        builder.call_args.kwargs["log_fn"]("worker log")
        return raw

    worker.run.side_effect = run
    account = RegistrationRunner().run(
        "github", executor_type=executor, proxy="http://127.0.0.1:7890", password=password,
        mailbox=mailbox, extra={"mail_provider": "fixture-mail", **options}, log_fn=logs.append,
    )
    builder.assert_called_once_with(
        headless=executor == "headless", proxy="http://127.0.0.1:7890", otp_callback=ANY, log_fn=ANY,
        executor_type=executor, keep_open_on_failure=keep_open, max_session_attempts=max_attempts,
        browser_config=settings,
    )
    worker.run.assert_called_once_with(email="user@example.com", password=expected_password)
    mailbox.wait_for_code.assert_called_once_with(
        mailbox_account, keyword="GitHub", timeout=180, before_ids={"before"}, code_pattern=r"\b(\d{6,8})\b",
    )
    phone.assert_not_called()
    captcha.assert_not_called()
    if password:
        generated.assert_not_called()
    else:
        generated.assert_called_once_with()
    assert logs == [
        "使用浏览器模式注册: user@example.com",
        "GitHub risk tip: mail provider 'fixture-mail' may be rejected; prefer outlook_email_api",
        "Waiting for GitHub launch code...", "GitHub launch code: 123456", "worker log",
    ]
    mail_snapshot = {
        "provider": "fixture-mail", "email": "user@example.com", "external_id": "mail-id",
        "extra": {"mailbox_provider_key": "fixture-mail"},
    }
    assert account == Account(
        platform="github", email="registered@example.com", password=expected_password,
        user_id="swiftotter1234", created_at=account.created_at,
        extra={
            "username": "swiftotter1234", "session_cookie": "sess-1",
            "cookies": json.dumps(cookies, ensure_ascii=False), "cookie_names": ["user_session"],
            "browser_backend": "camoufox", "account_overview": raw["account_overview"],
            "identity": {
                "identity_provider": "mailbox", "resolved_email": "user@example.com", "oauth_provider": "",
                "chrome_user_data_dir": "", "chrome_cdp_url": "", "metadata": {}, "mailbox": mail_snapshot,
            },
            "verification_mailbox": mail_snapshot,
            "provider_resources": [{
                "provider_type": "mailbox", "provider_key": "fixture-mail", "resource_id": "mail-id",
                "resource_value": "user@example.com", "credentials": mail_snapshot["extra"],
            }],
        },
    )


@pytest.mark.parametrize("provider, normalized", [
    (None, ""), ("", ""), ("   ", ""), ("outlook_email_api", ""),
    (" OUTLOOK_EMAIL_API ", ""), (" Other_Mailbox ", "other_mailbox"),
])
def test_github_registration_risk_tip_conditions_and_exact_text(monkeypatch, provider, normalized):
    worker = Mock()
    worker.run.return_value = {}
    monkeypatch.setattr("platforms.github.browser_register.GithubBrowserRegister", Mock(return_value=worker))
    env = Mock(
        executor_type="headless", headless=True, extra={"mail_provider": provider}, email="user@example.com",
        password="supplied-password",
    )
    GithubPlatform().register_browser(env)
    if normalized:
        env.log.assert_called_once_with(
            f"GitHub risk tip: mail provider '{normalized}' may be rejected; prefer outlook_email_api",
        )
    else:
        env.log.assert_not_called()
    env.phone_callback.assert_not_called()


def test_github_registration_rejects_non_browser_executor_before_resources():
    env = Mock(executor_type="protocol")
    with pytest.raises(RuntimeError, match="^GitHub registration only supports headed/headless browser$"):
        GithubPlatform().register_browser(env)
    assert env.mock_calls == []


def test_github_registration_preserves_worker_failure(monkeypatch):
    failure = RuntimeError("signup failed")
    worker = Mock()
    worker.run.side_effect = failure
    monkeypatch.setattr("platforms.github.browser_register.GithubBrowserRegister", Mock(return_value=worker))
    env = Mock(executor_type="headless", headless=True, extra={})
    with pytest.raises(RuntimeError) as raised:
        GithubPlatform().register_browser(env)
    assert raised.value is failure
    env.phone_callback.assert_not_called()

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


@pytest.mark.parametrize("proxy", [None, "http://127.0.0.1:8080"])
def test_check_valid_raises_on_unknown(monkeypatch, proxy):
    platform = GithubPlatform()
    client = Mock()
    client.return_value.check.return_value = github_status.WebCheck("unknown", error_code="network_error")

    monkeypatch.setattr("platforms.github.plugin.GithubAccountStatusClient", client)
    account = Account(platform="github", email="a@b.com", password="x", extra={"cookies": "[]"})
    with PlatformEnv(proxy=proxy) as env, pytest.raises(TemporaryUpstreamError, match="network_error"):
        platform.check_valid(account, env)
    client.assert_called_once_with(**({"proxy": proxy} if proxy else {}))
    client.return_value.check.assert_called_once_with("[]")
    assert vars(platform) == {}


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
        assert page.url == "https://github.com/session"
        assert page.body_text.lower().find("account was created successfully") >= 0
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





