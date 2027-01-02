from __future__ import annotations

from unittest.mock import Mock, call

import pytest

from app.platforms.platform_runtime import PlatformRuntime
from app.platforms.registration_env import RegistrationEnv
from core.identity import IdentityMaterial
from db.provider_definitions_repository import ProviderDefinitionsRepository
from db.provider_settings_repository import ProviderSettingsRepository
from platforms.base import BasePlatform, RegisterConfig
from platforms.registration import CaptchaConfigurationError, OtpTimeoutError
from providers.mailbox.base import MailboxAccount
from providers.sms.base import SmsActivation
from providers.sms.herosms import HeroSmsProvider


class EnvPlatform(BasePlatform):
    name = "chatgpt"
    display_name = "ChatGPT"
    supported_executors = ["protocol", "headless", "headed"]
    protocol_captcha_order = ("preferred", "backup")

    def check_valid(self, account):
        return True


def make_env(config=None, *, identity=None, **kwargs):
    return RegistrationEnv(
        EnvPlatform(config or RegisterConfig(executor_type="headless")),
        identity=identity or IdentityMaterial(), password="fixture-password", **kwargs,
    )


def test_registration_does_not_acquire_phone_until_requested():
    factory = Mock()
    with make_env(phone_callbacks_factory=factory):
        factory.assert_not_called()
    factory.assert_not_called()


@pytest.mark.parametrize("fails", [False, True], ids=["success", "failure"])
def test_registration_releases_requested_phone(fails):
    callback = Mock(return_value="18885551234")
    cleanup = Mock()
    factory = Mock(return_value=(callback, cleanup))
    env = make_env(phone_callbacks_factory=factory)

    def register():
        with env:
            factory.assert_not_called()
            assert env.phone_callback() is callback
            assert env.phone_callback()() == "18885551234"
            cleanup.assert_not_called()
            if fails:
                raise ValueError("worker failed")

    if fails:
        with pytest.raises(ValueError, match="worker failed"):
            register()
    else:
        register()
    factory.assert_called_once_with(env)
    cleanup.assert_called_once_with()


def test_registration_caches_unavailable_phone_callback():
    factory = Mock(return_value=(None, None))
    with make_env(phone_callbacks_factory=factory) as env:
        assert env.phone_callback() is None
        assert env.phone_callback() is None
    factory.assert_called_once_with(env)


class FakeExecutor:
    def __init__(self):
        self.close = Mock()

    def __enter__(self):
        return self

    def __exit__(self, *exc_details):
        self.close()


@pytest.mark.parametrize("executor_type, factory_path, options", [
    ("protocol", "protocol.ProtocolExecutor", {}),
    ("headless", "playwright.PlaywrightExecutor", {"headless": True}),
    ("headed", "playwright.PlaywrightExecutor", {"headless": False}),
])
def test_registration_executor_is_lazy_reused_and_closed(monkeypatch, executor_type, factory_path, options):
    executor = FakeExecutor()
    factory = Mock(return_value=executor)
    monkeypatch.setattr(f"platforms.executors.{factory_path}", factory)
    config = RegisterConfig(executor_type=executor_type, proxy="http://proxy.example.test:8080")
    with make_env(config):
        factory.assert_not_called()
    with make_env(config) as env:
        assert env.get_executor() is executor
        assert env.get_executor() is executor
        executor.close.assert_not_called()
    factory.assert_called_once_with(proxy=config.proxy, **options)
    executor.close.assert_called_once_with()


def test_registration_closes_executor_on_failure(monkeypatch):
    executor = FakeExecutor()
    monkeypatch.setattr("platforms.executors.protocol.ProtocolExecutor", Mock(return_value=executor))
    failure = ValueError("worker failed")
    with pytest.raises(ValueError) as caught, make_env(RegisterConfig(executor_type="protocol")) as env:
        env.get_executor()
        raise failure
    assert caught.value is failure
    executor.close.assert_called_once_with()


def test_turnstile_try_order_and_log_messages():
    solvers = {key: Mock() for key in ("enabled", "preferred", "backup")}
    solvers["enabled"].solve_turnstile.side_effect = RuntimeError("provider unavailable")
    solvers["preferred"].solve_turnstile.return_value = " "
    solvers["backup"].solve_turnstile.return_value = " token "
    factory = Mock(side_effect=lambda key, extra: solvers[key])
    log = Mock()
    with make_env(
        RegisterConfig(executor_type="protocol"),
        captcha_keys=lambda: [" ENABLED ", "manual", "enabled"],
        captcha_configured=lambda key, extra: key in solvers,
        captcha_factory=factory,
    ) as env:
        env.log_fn = log
        assert env.solve_turnstile("https://example.test", "site-key") == "token"
        assert log.call_args_list == [
            call("尝试 Turnstile provider: enabled"),
            call("Turnstile provider 失败: enabled -> provider unavailable"),
            call("尝试 Turnstile provider: preferred"),
            call("Turnstile provider 失败: preferred -> 未返回有效 token"),
            call("尝试 Turnstile provider: backup"),
        ]
    assert factory.call_args_list == [call(key, env.extra) for key in solvers]
    for solver in solvers.values():
        assert solver.mock_calls == [call.ensure_ready(), call.solve_turnstile("https://example.test", "site-key")]


@pytest.mark.parametrize("requested, provider_key", [("missing-provider", None), ("auto", "missing-provider")])
def test_explicit_unconfigured_captcha_raises(requested, provider_key):
    factory = Mock()
    with make_env(
        captcha_solver=requested, captcha_factory=factory, captcha_configured=lambda key, extra: False,
    ) as env, pytest.raises(CaptchaConfigurationError) as caught:
        env.get_captcha(provider_key)
    assert str(caught.value) == "missing-provider 未配置，无法创建验证码解决器"
    factory.assert_not_called()


@pytest.mark.parametrize("executor, message", [
    ("protocol", "协议模式未配置可用的验证码 provider，请先启用并配置至少一个验证码 provider"),
    ("headless", "浏览器模式未配置默认验证码 provider，请先在设置页启用并设为默认"),
])
def test_no_available_captcha_raises_configuration_error(executor, message):
    factory = Mock()
    with make_env(
        RegisterConfig(executor_type=executor), captcha_factory=factory,
        captcha_keys=lambda: ["unconfigured", "manual"], captcha_configured=lambda key, extra: key == "manual",
    ) as env:
        with pytest.raises(CaptchaConfigurationError) as caught:
            env.get_captcha()
        assert str(caught.value) == message
        with pytest.raises(CaptchaConfigurationError) as caught:
            env.solve_turnstile("https://example.test", "site-key")
        assert str(caught.value) == "未找到可用的 Turnstile 验证码 provider"
    factory.assert_not_called()


def test_mail_callbacks_keep_otp_snapshot_and_refresh_link_ids():
    account = MailboxAccount(email="test@example.test")
    mailbox = Mock()
    mailbox.wait_for_code.return_value = "123456"
    mailbox.wait_for_link.return_value = "https://example.test"
    mailbox.get_current_ids.side_effect = [{"first-link"}, {"second-link"}]
    identity = IdentityMaterial(mailbox_account=account, before_ids={"initial"})
    with make_env(identity=identity, mailbox=mailbox) as env:
        env.log_fn = Mock()
        otp = env.otp_callback(keyword="otp", timeout=90, code_pattern=r"\d+", wait_message="waiting", success_label="code")
        link = env.link_callback(keyword="link", preview_chars=8)
        assert mailbox.mock_calls == []
        assert otp() == "123456"
        assert link() == env.wait_link(keyword="link", timeout=15)
        assert env.log_fn.call_args_list == [
            call("waiting"), call("code: 123456"),
            call("等待验证链接邮件..."), call("验证链接: https://..."),
            call("等待验证链接邮件..."), call("验证链接: https://example.test"),
        ]
    assert mailbox.mock_calls == [
        call.wait_for_code(account, keyword="otp", before_ids={"initial"}, timeout=90, code_pattern=r"\d+"),
        call.get_current_ids(account),
        call.wait_for_link(account, keyword="link", before_ids={"first-link"}),
        call.get_current_ids(account),
        call.wait_for_link(account, keyword="link", before_ids={"second-link"}, timeout=15),
    ]


@pytest.mark.parametrize("method, provider_method, wait_message", [
    ("wait_otp", "wait_for_code", "等待验证码..."),
    ("wait_link", "wait_for_link", "等待验证链接邮件..."),
])
def test_mail_callback_returns_empty_values_and_propagates_timeouts(method, provider_method, wait_message):
    mailbox = Mock()
    identity = IdentityMaterial(mailbox_account=MailboxAccount(email="test@example.test"))
    poll = getattr(mailbox, provider_method)
    with make_env(identity=identity, mailbox=mailbox) as env:
        env.log_fn = Mock()
        wait = getattr(env, method)
        poll.side_effect = ["", None]
        assert wait() == ""
        assert wait() is None
        for error in (TimeoutError, OtpTimeoutError):
            failure = error("provider timed out")
            poll.side_effect = failure
            with pytest.raises(error) as caught:
                wait()
            assert caught.value is failure
        assert env.log_fn.call_args_list == [call(wait_message)] * 4


def test_registration_timeout_and_config_lookup():
    config = RegisterConfig(executor_type="protocol", extra={"empty": "", "override": "42", "fallback": 120})
    settings = {"key": "value"}
    with make_env(config, config_getter=settings.get, config_all=lambda: settings) as env:
        assert env.timeout("empty", "override", "fallback", default=10) == 42
        assert env.timeout("missing", default=10) == 10
        assert env.get_config("key") == "value"
        assert env.get_config("missing", "default") == "default"
        assert env.get_config_all() == settings


def test_registration_phone_factory_loads_saved_auth_and_uses_task_proxy(monkeypatch):
    definitions = ProviderDefinitionsRepository()
    definition = definitions.save(
        definition_id=None, provider_type="sms", provider_key="custom-sms",
        label="Custom SMS", description="", driver_type="herosms_api",
    )
    ProviderSettingsRepository().save(
        definition_id=definition.id, display_name="Custom SMS", enabled=True,
        is_default=True, config={"sms_service": "fixture", "sms_country": "187"},
        auth={"herosms_api_key": "fixture-key"},
    )
    config = PlatformRuntime.registration_config(
        proxy="http://proxy.example.test:8080", extra={"sms_country": "52"},
    )
    allocations = []

    def allocate(provider, *, service, country):
        assert provider.api_key == "fixture-key"
        assert provider.proxies == {"http": config.proxy, "https": config.proxy}
        allocations.append((service, country))
        return SmsActivation(activation_id="fixture", phone_number="+15551234567")

    monkeypatch.setattr(HeroSmsProvider, "get_number", allocate)
    monkeypatch.setattr(HeroSmsProvider, "cancel", lambda _self, _activation_id: True)
    with make_env(config) as env:
        callback = env.phone_callback()
        assert callback.provider is None
        assert allocations == []
        assert callback() == "+15551234567"
        assert allocations == [("fixture", "52")]
