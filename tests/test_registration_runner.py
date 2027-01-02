from unittest.mock import Mock, call

import pytest

from app.platforms import registration_runner
from app.providers import provider_factory
from core.schemas import Account, AccountStatus
from platforms.base import BasePlatform
from platforms.operations import CheckResult
from platforms.registration import (
    BrowserReuseRequiredError,
    CaptchaConfigurationError,
    IdentityResolutionError,
    RegistrationResult,
    RegistrationUnsupportedError,
)
from providers.mailbox.base import MailboxAccount


EMAIL = "user@example.test"


class FakePlatform(BasePlatform):
    name = "fixture"
    display_name = "Fixture"
    supported_executors = ["protocol", "headless", "headed"]
    supported_identity_modes = ["mailbox", "oauth_browser"]

    def check_valid(self, account, env):
        return CheckResult(True)

    def default_password(self):
        return "generated-password"


@pytest.fixture
def runner(monkeypatch):
    def get_platform(name):
        assert name == FakePlatform.name
        return FakePlatform

    monkeypatch.setattr(registration_runner, "get", get_platform)
    return registration_runner.RegistrationRunner()


@pytest.fixture
def mailbox():
    account = MailboxAccount(email=EMAIL, external_id="mail-id", extra={
        "auth": {"mail_token": "fixture-mail-credential"}, "metadata": {"folder": "inbox"}, "internal": "ignored",
    })
    return Mock(provider_key="fixture-mail", **{
        "acquire_mailbox.return_value": account,
        "get_current_ids.return_value": {"before"},
    })


@pytest.mark.parametrize("executor_type, mode, entry, route_log", [
    ("protocol", "mail", "register_protocol", f"邮箱: {EMAIL}"),
    ("headless", "mailbox", "register_browser", f"使用浏览器模式注册: {EMAIL}"),
    ("headed", "mailbox", "register_browser", f"使用浏览器模式注册: {EMAIL}"),
    ("protocol", "oauth", "register_oauth", None),
    ("headless", "oauth_browser", "register_oauth", f"使用浏览器模式注册: {EMAIL}"),
    ("headed", "oauth_browser", "register_oauth", f"使用浏览器模式注册: {EMAIL}"),
])
def test_runner_dispatches_one_entry(monkeypatch, runner, mailbox, executor_type, mode, entry, route_log):
    worker = Mock(return_value=RegistrationResult(email=EMAIL, password="worker-result"))
    monkeypatch.setattr(FakePlatform, entry, worker)
    log_fn = Mock()
    account = runner.run(
        "fixture", executor_type=executor_type, email=EMAIL, password="provided-password", mailbox=mailbox,
        extra={"identity_provider": mode}, proxy="http://proxy.example.test:8080", log_fn=log_fn,
    )

    worker.assert_called_once()
    env, = worker.call_args.args
    assert (env.platform_name, env.platform_display_name) == ("fixture", "Fixture")
    assert env.email == EMAIL
    assert env.mailbox is mailbox
    assert env.proxy == "http://proxy.example.test:8080"
    assert env.password == "provided-password"
    assert env.executor_type == executor_type
    assert env.headless is (executor_type == "headless")
    assert account.password == "worker-result"
    assert log_fn.call_args_list == ([call(route_log)] if route_log else [])
    if entry == "register_oauth":
        assert mailbox.mock_calls == []


@pytest.mark.parametrize("supported, expected", [
    (["headed", "headless", "protocol"], "protocol"),
    (["headed", "headless"], "headless"),
    (["headed"], "headed"),
])
def test_runner_default_executor_priority(monkeypatch, runner, capsys, supported, expected):
    monkeypatch.setattr(FakePlatform, "supported_executors", supported)
    worker = Mock(return_value=RegistrationResult(email=EMAIL, password=""))
    monkeypatch.setattr(FakePlatform, "register_oauth", worker)
    log_fn = Mock()
    runner.run("fixture", extra={"identity_provider": "oauth"}, log_fn=log_fn)
    assert worker.call_args.args[0].executor_type == expected
    assert capsys.readouterr().out == f"[debug] executor_type default → {expected}\n"
    assert log_fn.call_args_list == ([call("使用浏览器模式注册: (oauth)")] if expected != "protocol" else [])


@pytest.mark.parametrize("options, message", [
    ({"executor_type": "unknown"}, "Fixture 暂不支持 'unknown' 执行器，当前支持: ['protocol', 'headless', 'headed']"),
    ({"extra": {"identity_provider": " Unknown "}}, "Fixture 暂不支持 identity_provider='unknown'，当前支持: ['mailbox', 'oauth_browser']"),
    ({}, "Fixture 未声明任何 supported_executors"),
])
def test_runner_rejects_unsupported_executor_and_identity(monkeypatch, runner, mailbox, options, message):
    if not options:
        monkeypatch.setattr(FakePlatform, "supported_executors", [])
    with pytest.raises(NotImplementedError) as caught:
        runner.run("fixture", mailbox=mailbox, **options)
    assert type(caught.value) is NotImplementedError
    assert str(caught.value) == message
    assert mailbox.mock_calls == []


@pytest.mark.parametrize("executor_type, mode, message", [
    ("protocol", "mailbox", "Fixture 未实现协议邮箱注册适配器"),
    ("headed", "mailbox", "Fixture 未实现浏览器注册适配器"),
    ("protocol", "oauth", "Fixture 未实现 OAuth 注册"),
])
def test_runner_rejects_unimplemented_entry(runner, mailbox, executor_type, mode, message):
    with pytest.raises(RegistrationUnsupportedError) as caught:
        runner.run("fixture", executor_type=executor_type, mailbox=mailbox, extra={"identity_provider": mode})
    assert str(caught.value) == message


@pytest.mark.parametrize("executor_type", ["protocol", "headless"])
def test_runner_rejects_disallowed_oauth_executor(monkeypatch, runner, mailbox, executor_type):
    monkeypatch.setattr(FakePlatform, "oauth_executors", ("headed",))
    worker = Mock()
    monkeypatch.setattr(FakePlatform, "register_oauth", worker)
    with pytest.raises(RegistrationUnsupportedError) as caught:
        runner.run("fixture", executor_type=executor_type, mailbox=mailbox, extra={"identity_provider": "oauth"})
    assert str(caught.value) == "Fixture 当前 OAuth 仅支持 executor_type=headed"
    worker.assert_not_called()
    assert mailbox.mock_calls == []


def test_runner_requires_reusable_browser_for_headless_oauth(monkeypatch, runner):
    monkeypatch.setattr(FakePlatform, "oauth_headless_requires_reuse", True)
    worker = Mock()
    monkeypatch.setattr(FakePlatform, "register_oauth", worker)
    with pytest.raises(BrowserReuseRequiredError) as caught:
        runner.run("fixture", executor_type="headless", extra={"identity_provider": "oauth", "chrome_cdp_url": " "})
    assert str(caught.value) == (
        "Fixture 无头 OAuth 需要配置 chrome_user_data_dir 或 chrome_cdp_url，以便复用本机已登录的浏览器会话"
    )
    worker.assert_not_called()


@pytest.mark.parametrize("reuse", [
    {"chrome_user_data_dir": "profile"}, {"chrome_cdp_url": "http://localhost:9222"},
])
def test_runner_accepts_either_browser_reuse_setting(monkeypatch, runner, reuse):
    monkeypatch.setattr(FakePlatform, "oauth_headless_requires_reuse", True)
    worker = Mock(return_value=RegistrationResult(email=EMAIL, password="", status="invalid-status"))
    monkeypatch.setattr(FakePlatform, "register_oauth", worker)
    account = runner.run("fixture", executor_type="headless", extra={
        "identity_provider": "oauth", "oauth_provider": "google-oauth2", "oauth_email_hint": EMAIL, **reuse,
    })

    env, = worker.call_args.args
    assert env.oauth_provider == "google"
    assert env.email == EMAIL
    assert account.status is AccountStatus.REGISTERED
    assert account.extra == {"identity": {
        "identity_provider": "oauth_browser", "oauth_provider": "google", "resolved_email": EMAIL,
        "chrome_user_data_dir": reuse.get("chrome_user_data_dir", ""),
        "chrome_cdp_url": reuse.get("chrome_cdp_url", ""), "metadata": {"oauth_email_hint": EMAIL},
    }}


@pytest.mark.parametrize("executor_type", ["protocol", "headless", "headed"])
@pytest.mark.parametrize("email", [None, EMAIL], ids=["missing-email", "missing-mailbox"])
def test_runner_requires_email_and_mailbox(runner, executor_type, email):
    if not email:
        error = ValueError
        message = "Fixture 注册流程未获取到可用邮箱，请提供 email 或配置支持的 identity_provider"
    elif executor_type == "protocol":
        error = IdentityResolutionError
        message = "Fixture 注册流程依赖 mailbox provider，当前未获取到邮箱账号"
    else:
        error = IdentityResolutionError
        message = "Fixture 浏览器邮箱注册依赖 mailbox provider"
    with pytest.raises(error) as caught:
        runner.run("fixture", executor_type=executor_type, email=email)
    assert type(caught.value) is error
    assert str(caught.value) == message


@pytest.mark.parametrize("mode, entry", [("mailbox", "register_protocol"), ("oauth", "register_oauth")])
def test_default_password_precedes_identity_resolution(monkeypatch, runner, mailbox, mode, entry):
    events = Mock()
    events.password.return_value = "generated-password"
    events.provider.side_effect = registration_runner.create_identity_provider
    monkeypatch.setattr(FakePlatform, "default_password", events.password)
    monkeypatch.setattr(registration_runner, "create_identity_provider", events.provider)
    events.register.return_value = RegistrationResult(email=EMAIL, password="")
    monkeypatch.setattr(FakePlatform, entry, events.register)
    runner.run("fixture", executor_type="protocol", mailbox=mailbox, extra={"identity_provider": mode})
    assert [event[0] for event in events.mock_calls] == ["password", "provider", "register"]
    assert events.register.call_args.args[0].password == "generated-password"


def test_runner_preserves_none_default_password(monkeypatch, runner, mailbox):
    monkeypatch.setattr(FakePlatform, "default_password", Mock(return_value=None))
    worker = Mock(return_value=RegistrationResult(email=EMAIL, password=""))
    monkeypatch.setattr(FakePlatform, "register_protocol", worker)
    runner.run("fixture", executor_type="protocol", mailbox=mailbox)
    assert worker.call_args.args[0].password is None


def test_runner_passes_explicit_captcha_setting(monkeypatch, runner, mailbox):
    configured = Mock(return_value=False)
    enabled = Mock(return_value=["available"])
    factory = Mock()
    monkeypatch.setattr(provider_factory, "has_captcha_configured", configured)
    monkeypatch.setattr(provider_factory, "enabled_captcha_keys", enabled)
    monkeypatch.setattr(provider_factory, "create_captcha_solver", factory)

    def register(env):
        env.get_captcha()

    monkeypatch.setattr(FakePlatform, "register_protocol", Mock(side_effect=register))
    with pytest.raises(CaptchaConfigurationError) as caught:
        runner.run("fixture", executor_type="protocol", captcha_solver=" Missing-Provider ", mailbox=mailbox)
    assert str(caught.value) == "missing-provider 未配置，无法创建验证码解决器"
    configured.assert_called_once_with("missing-provider", {})
    enabled.assert_not_called()
    factory.assert_not_called()


@pytest.mark.parametrize("provider_key", ["fixture-mail", ""], ids=["mailbox-provider", "configured-provider"])
def test_runner_preserves_result_fields_and_attaches_mailbox_metadata(monkeypatch, runner, mailbox, provider_key):
    mailbox.provider_key = provider_key
    existing_resource = {"provider_type": "sms", "provider_key": "fixture-sms"}
    result = RegistrationResult(
        email="result@example.test", password="worker-password", user_id="id", region="region", token="token",
        status="trial", trial_end_time=123, extra={"worker": "data", "provider_resources": [existing_resource]},
    )
    monkeypatch.setattr(FakePlatform, "register_protocol", Mock(return_value=result))
    account = runner.run("fixture", mailbox=mailbox, extra={"mail_provider": "configured-mail"})

    credentials = {"auth": {"mail_token": "fixture-mail-credential"}, "metadata": {"folder": "inbox"}}
    if provider_key:
        credentials["mailbox_provider_key"] = provider_key
    key = provider_key or "configured-mail"
    mail = {"provider": key, "email": EMAIL, "external_id": "mail-id", "extra": credentials}
    assert type(account) is Account
    assert account.status is AccountStatus.TRIAL
    assert vars(account) == dict(
        platform="fixture", email=result.email, password=result.password, user_id="id", region="region", token="token",
        status=AccountStatus.TRIAL, trial_end_time=123, created_at=account.created_at,
        extra={
            "worker": "data",
            "identity": {
                "identity_provider": "mailbox", "resolved_email": EMAIL, "oauth_provider": "",
                "chrome_user_data_dir": "", "chrome_cdp_url": "", "metadata": {}, "mailbox": mail,
            },
            "verification_mailbox": mail,
            "provider_resources": [existing_resource, {
                "provider_type": "mailbox", "provider_key": key, "resource_id": "mail-id",
                "resource_value": EMAIL, "credentials": credentials,
            }],
        },
    )
    assert result.extra == {"worker": "data", "provider_resources": [existing_resource]}
