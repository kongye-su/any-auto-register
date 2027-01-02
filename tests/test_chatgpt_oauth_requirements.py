from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from app.platforms.registration_runner import RegistrationRunner
from platforms.chatgpt import browser_register as browser_register_module
from platforms.chatgpt import register as registration_module
from platforms.chatgpt.plugin import (
    ChatGPTPlatform,
    _assert_complete_oauth_callback,
)


def test_assert_complete_oauth_callback_accepts_complete_payload():
    _assert_complete_oauth_callback({
        "account_id": "acct_123",
        "access_token": "at_123",
        "refresh_token": "rt_123",
        "id_token": "id_123",
    })


def test_assert_complete_oauth_callback_rejects_partial_payload():
    with pytest.raises(RuntimeError, match="完整 OAuth callback"):
        _assert_complete_oauth_callback({
            "account_id": "acct_123",
            "access_token": "at_123",
            "refresh_token": "",
            "id_token": "",
        })


def test_generate_chatgpt_registration_password_meets_openai_strength_requirements():
    for _ in range(8):
        password = ChatGPTPlatform().default_password()
        assert len(password) >= 12
        assert any(ch.islower() for ch in password)
        assert any(ch.isupper() for ch in password)
        assert any(ch.isdigit() for ch in password)
        assert any(ch in ",._!@#" for ch in password)


@pytest.mark.parametrize("complete", [True, False], ids=["complete", "missing-tokens"])
def test_protocol_mailbox_registration_checks_oauth_and_preserves_password(monkeypatch, complete):
    email = "user@example.com"
    supplied = "supplied-" + "value"
    mailbox = Mock()
    mailbox.acquire_mailbox.return_value = SimpleNamespace(email=email, external_id="mailbox-id", extra={})
    mailbox.get_current_ids.return_value = set()
    engine = Mock()
    engine.run.return_value = SimpleNamespace(
        success=True,
        email=email,
        password="",
        account_id="acct_123",
        access_token="at_123",
        refresh_token="rt_123" if complete else "",
        id_token="id_123" if complete else "",
        session_token="",
        workspace_id="",
    )
    monkeypatch.setattr(registration_module, "RegistrationEngine", Mock(return_value=engine))

    runner = RegistrationRunner()
    if complete:
        account = runner.run("chatgpt", executor_type="protocol", mailbox=mailbox, password=supplied)
        assert account.password == supplied
    else:
        with pytest.raises(RuntimeError, match="完整 OAuth callback，缺少: refresh_token, id_token"):
            runner.run("chatgpt", executor_type="protocol", mailbox=mailbox, password=supplied)

    engine.run.assert_called_once_with()
    assert engine.email == email
    assert engine.password == supplied


def test_browser_register_run_rejects_session_fallback(monkeypatch):
    class FakePage:
        def __init__(self):
            self.url = "about:blank"
            self.context = SimpleNamespace(cookies=lambda: [])

        def goto(self, url, **kwargs):
            self.url = url

    class FakeBrowser:
        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

        def new_page(self):
            return FakePage()

    monkeypatch.setattr(browser_register_module, "Camoufox", lambda **kwargs: FakeBrowser())
    monkeypatch.setattr(browser_register_module, "_browser_registration_flow", lambda *args, **kwargs: {"page_type": "chatgpt_home"})
    monkeypatch.setattr(browser_register_module, "_click_first", lambda page, selectors, timeout=3: setattr(page, "url", "https://auth.openai.com/log-in") or selectors[0])
    monkeypatch.setattr(browser_register_module, "_get_cookies", lambda page: {})
    monkeypatch.setattr(browser_register_module, "_do_codex_oauth", lambda *args, **kwargs: None)
    monkeypatch.setattr(browser_register_module.ChatGPTBrowserRegister, "_retry_oauth_fresh_browser", lambda self, email, password: None)
    monkeypatch.setattr(browser_register_module.time, "sleep", lambda seconds: None)

    worker = browser_register_module.ChatGPTBrowserRegister(
        headless=True,
        proxy=None,
        otp_callback=None,
        log_fn=lambda message: None,
    )

    with pytest.raises(RuntimeError, match="已拒绝回退"):
        worker.run(email="user@example.com", password="Secret123!")


def test_browser_register_excludes_default_ubo_addon(monkeypatch):
    seen_launches = []

    class FakePage:
        context = SimpleNamespace(cookies=lambda: [])

    class FakeBrowser:
        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

        def new_page(self):
            return FakePage()

    def fake_camoufox(**kwargs):
        seen_launches.append(kwargs)
        return FakeBrowser()

    monkeypatch.setattr(browser_register_module, "Camoufox", fake_camoufox)
    monkeypatch.setattr(browser_register_module, "_browser_registration_flow", lambda *args, **kwargs: {"page_type": "chatgpt_home"})
    monkeypatch.setattr(browser_register_module, "_get_cookies", lambda page: {})
    monkeypatch.setattr(browser_register_module, "_do_codex_oauth", lambda *args, **kwargs: {
        "account_id": "acct_123",
        "access_token": "at_123",
        "refresh_token": "rt_123",
        "id_token": "id_123",
    })

    worker = browser_register_module.ChatGPTBrowserRegister(
        headless=True,
        proxy=None,
        otp_callback=None,
        log_fn=lambda message: None,
    )

    result = worker.run(email="user@example.com", password="Secret123!")

    assert result["access_token"] == "at_123"
    assert len(seen_launches) == 2
    for launch_opts in seen_launches:
        assert browser_register_module.DefaultAddons.UBO in launch_opts["exclude_addons"]
