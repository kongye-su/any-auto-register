from __future__ import annotations

from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import ANY, Mock

import pytest

from app.platforms.registration_env import RegistrationEnv
from app.platforms.registration_runner import RegistrationRunner
from core.schemas import Account, AccountStatus
from platforms.grok.plugin import GrokPlatform
from platforms.grok.protocol_register import GrokProtocolMailboxWorker
from platforms.grok.protocol_signup.models import ProtocolRegistrationResult


class FakeSolver:
    def __init__(self):
        self.calls = []

    def solve_turnstile(self, page_url, site_key):
        self.calls.append((page_url, site_key))
        return "captcha-token"


class FakeClient:
    def __init__(self):
        self.calls = []

    def register(self, **kwargs):
        self.calls.append(kwargs)
        assert kwargs["receive_otp"]() == "ABC-123"
        assert kwargs["solve_turnstile"]("signup-url", "site-key") == "captcha-token"
        return ProtocolRegistrationResult(
            email=kwargs["email"],
            password=kwargs["password"],
            given_name="Given",
            family_name="Family",
            sso="read-cookie",
            sso_rw="write-cookie",
            metadata={
                "registration_mode": "protocol",
                "protocol_engine": "xconsole",
                "protocol_version": "1",
                "sso_source": "cookie_jar",
                "stage_timings_ms": {"total": 10},
            },
        )


class PassthroughCaptchaController:
    def solve(self, solver, page_url, site_key):
        return solver.solve_turnstile(page_url, site_key)


def test_worker_adapts_current_otp_captcha_proxy_and_result_shape():
    solver = FakeSolver()
    client = FakeClient()
    logs = []
    worker = GrokProtocolMailboxWorker(
        captcha_solver=solver,
        proxy="http://127.0.0.1:7890",
        log_fn=logs.append,
        client=client,
        admission_controller=SimpleNamespace(slot=nullcontext),
        captcha_controller=PassthroughCaptchaController(),
    )

    result = worker.run(
        email="person@example.com",
        password="Password1!",
        otp_callback=lambda: "ABC-123",
    )

    assert solver.calls == [("signup-url", "site-key")]
    assert result == {
        "email": "person@example.com",
        "password": "Password1!",
        "given_name": "Given",
        "family_name": "Family",
        "sso": "read-cookie",
        "sso_rw": "write-cookie",
        "registration_mode": "protocol",
        "protocol_engine": "xconsole",
        "protocol_version": "1",
        "sso_source": "cookie_jar",
        "stage_timings_ms": {"total": 10},
    }


def test_protocol_mailbox_public_import_uses_new_worker_without_moving_oauth():
    from platforms.grok.protocol_mailbox import (
        GrokProtocolMailboxWorker as PublicWorker,
        GrokProtocolOauthWorker,
    )

    assert PublicWorker is GrokProtocolMailboxWorker
    assert GrokProtocolOauthWorker.__module__ == "platforms.grok.protocol_mailbox"


@pytest.mark.parametrize("executor", ["protocol", "headless", "headed"])
def test_platform_mailbox_registration_preserves_worker_callbacks_and_account(monkeypatch, executor):
    raw = {
        "email": "registered@example.com",
        "password": "worker-password",
        "sso": "read-cookie",
        "sso_rw": "write-cookie",
        "given_name": "Given",
        "family_name": "Family",
        "registration_mode": executor,
        "protocol_engine": "xconsole",
        "protocol_version": "1",
        "sso_source": "cookie_jar",
        "stage_timings_ms": {"total": 10},
    }
    worker = Mock()
    builder = Mock(return_value=worker)
    target = (
        "platforms.grok.protocol_mailbox.GrokProtocolMailboxWorker"
        if executor == "protocol" else "platforms.grok.browser_register.GrokBrowserRegister"
    )
    monkeypatch.setattr(target, builder)
    captcha = Mock(return_value=FakeSolver())
    monkeypatch.setattr(RegistrationEnv, "get_captcha", captcha)
    phone = Mock()
    monkeypatch.setattr("app.providers.provider_factory.build_phone_callbacks", phone)
    mailbox_account = SimpleNamespace(email="person@example.com", external_id="mail-id", extra={})
    mailbox = Mock(provider_key="fixture-mail")
    mailbox.acquire_mailbox.return_value = mailbox_account
    mailbox.get_current_ids.return_value = {"before"}
    mailbox.wait_for_code.return_value = "ABC-123"
    logs = []

    def run(**kwargs):
        callback = kwargs["otp_callback"] if executor == "protocol" else builder.call_args.kwargs["otp_callback"]
        assert callback() == "ABC-123"
        builder.call_args.kwargs["log_fn"]("worker log")
        return raw

    worker.run.side_effect = run
    account = RegistrationRunner().run(
        "grok", executor_type=executor, proxy="http://127.0.0.1:7890",
        password="Password1!", mailbox=mailbox,
        extra={"mail_provider": "fixture-mail"}, log_fn=logs.append,
    )

    expected_builder = dict(proxy="http://127.0.0.1:7890", log_fn=ANY)
    expected_run = dict(email="person@example.com", password="Password1!")
    if executor == "protocol":
        expected_builder["captcha_solver"] = captcha.return_value
        expected_run["otp_callback"] = ANY
        captcha.assert_called_once_with()
    else:
        expected_builder.update(headless=executor == "headless", otp_callback=ANY)
        captcha.assert_not_called()
    builder.assert_called_once_with(**expected_builder)
    worker.run.assert_called_once_with(**expected_run)
    mailbox.wait_for_code.assert_called_once_with(
        mailbox_account, keyword="", before_ids={"before"}, code_pattern=r"[A-Z0-9]{3}-[A-Z0-9]{3}",
    )
    phone.assert_not_called()
    assert logs == [
        "邮箱: person@example.com" if executor == "protocol" else "使用浏览器模式注册: person@example.com",
        "等待验证码...", "验证码: ABC-123", "worker log",
    ]
    mail_snapshot = {
        "provider": "fixture-mail", "email": "person@example.com", "external_id": "mail-id",
        "extra": {"mailbox_provider_key": "fixture-mail"},
    }
    assert account == Account(
        platform="grok", email=raw["email"], password=raw["password"],
        status=AccountStatus.REGISTERED, created_at=account.created_at,
        extra={
            **{key: value for key, value in raw.items() if key not in {"email", "password"}},
            "identity": {
                "identity_provider": "mailbox", "resolved_email": "person@example.com", "oauth_provider": "",
                "chrome_user_data_dir": "", "chrome_cdp_url": "", "metadata": {}, "mailbox": mail_snapshot,
            },
            "verification_mailbox": mail_snapshot,
            "provider_resources": [{
                "provider_type": "mailbox", "provider_key": "fixture-mail", "resource_id": "mail-id",
                "resource_value": "person@example.com", "credentials": mail_snapshot["extra"],
            }],
        },
    )


@pytest.mark.parametrize("executor", ["protocol", "headed"])
@pytest.mark.parametrize("timeouts, expected_timeout", [
    ({}, 300), ({"manual_oauth_timeout": "321"}, 321),
    ({"browser_oauth_timeout": "123", "manual_oauth_timeout": "321"}, 123),
    ({"browser_oauth_timeout": "", "manual_oauth_timeout": "321"}, 321),
])
def test_platform_oauth_preserves_browser_runner_and_result(monkeypatch, executor, timeouts, expected_timeout):
    oauth = Mock(return_value={"email": "registered@example.com", "password": "", "sso": "sso-cookie"})
    monkeypatch.setattr("platforms.grok.browser_oauth.register_with_browser_oauth", oauth)
    token_worker = Mock()
    monkeypatch.setattr("platforms.grok.protocol_mailbox.GrokProtocolOauthWorker", token_worker)
    phone = Mock()
    monkeypatch.setattr("app.providers.provider_factory.build_phone_callbacks", phone)
    captcha = Mock()
    monkeypatch.setattr(RegistrationEnv, "get_captcha", captcha)
    logs = []
    account = RegistrationRunner().run(
        "grok", executor_type=executor, proxy="http://127.0.0.1:7890", password="supplied-password",
        email="person@example.com", log_fn=logs.append,
        extra={
            "identity_provider": "oauth_browser", "oauth_provider": "google",
            "chrome_user_data_dir": "profile-dir", "chrome_cdp_url": "http://localhost:9222", **timeouts,
        },
    )
    oauth.assert_called_once_with(
        proxy="http://127.0.0.1:7890", oauth_provider="google", email_hint="person@example.com",
        timeout=expected_timeout, log_fn=ANY, headless=False,
        chrome_user_data_dir="profile-dir", chrome_cdp_url="http://localhost:9222",
    )
    oauth.call_args.kwargs["log_fn"]("oauth log")
    assert logs == (["使用浏览器模式注册: person@example.com"] if executor == "headed" else []) + ["oauth log"]
    token_worker.assert_not_called()
    phone.assert_not_called()
    captcha.assert_not_called()
    assert GrokPlatform.oauth_executors == ("protocol", "headed")
    assert GrokPlatform.oauth_headless_requires_reuse is False
    assert account == Account(
        platform="grok", email="registered@example.com", password="", created_at=account.created_at,
        extra={
            "sso": "sso-cookie", "sso_rw": "", "given_name": "", "family_name": "",
            "identity": {
                "identity_provider": "oauth_browser", "resolved_email": "person@example.com",
                "oauth_provider": "google", "chrome_user_data_dir": "profile-dir",
                "chrome_cdp_url": "http://localhost:9222", "metadata": {"oauth_email_hint": ""},
            },
        },
    )


def test_platform_rejects_headless_oauth_before_worker(monkeypatch):
    oauth = Mock()
    monkeypatch.setattr("platforms.grok.browser_oauth.register_with_browser_oauth", oauth)
    with pytest.raises(RuntimeError, match="^Grok 当前 OAuth 仅支持 executor_type=protocol, headed$"):
        RegistrationRunner().run(
            "grok", executor_type="headless",
            extra={"identity_provider": "oauth_browser", "chrome_user_data_dir": "profile-dir"},
        )
    oauth.assert_not_called()
