from __future__ import annotations

from types import SimpleNamespace

from platforms.base import RegisterConfig
from providers.sms.base import SmsActivation
from core.registration import BrowserRegistrationAdapter, BrowserRegistrationFlow, RegistrationContext, RegistrationResult
from infrastructure.platform_runtime import PlatformRuntime
from infrastructure.provider_definitions_repository import ProviderDefinitionsRepository
from infrastructure.provider_settings_repository import ProviderSettingsRepository
from providers.sms.herosms import HeroSmsProvider


def test_browser_flow_wires_phone_callback_and_runs_cleanup():
    events = []

    def fake_build_phone_callbacks(ctx):
        service = ctx.platform_name
        events.append(("build", service))
        return (lambda: "18885551234", lambda: events.append(("cleanup", service)))

    ctx = RegistrationContext(
        platform_name="chatgpt",
        platform_display_name="ChatGPT",
        platform=SimpleNamespace(mailbox=None),
        identity=SimpleNamespace(
            email="user@example.com",
            has_mailbox=True,
            identity_provider="mailbox",
        ),
        config=RegisterConfig(executor_type="headless", phone_callbacks=fake_build_phone_callbacks),
        email="user@example.com",
        password="Secret123!",
        log_fn=lambda message: None,
    )

    def build_worker(ctx, artifacts):
        assert callable(artifacts.phone_callback)
        return SimpleNamespace(phone_callback=artifacts.phone_callback)

    def run_worker(worker, ctx, artifacts):
        events.append(("callback", worker.phone_callback()))
        return {"email": ctx.identity.email, "password": ctx.password}

    adapter = BrowserRegistrationAdapter(
        result_mapper=lambda ctx, raw: RegistrationResult(email=raw["email"], password=raw["password"]),
        browser_worker_builder=build_worker,
        browser_register_runner=run_worker,
    )

    result = BrowserRegistrationFlow(adapter).run(ctx)

    assert result.email == "user@example.com"
    assert ("build", "chatgpt") in events
    assert ("callback", "18885551234") in events
    assert ("cleanup", "chatgpt") in events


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
    ctx = RegistrationContext(
        platform_name="chatgpt", platform_display_name="ChatGPT", platform=None,
        identity=None, config=config, email=None, password=None, log_fn=lambda _message: None,
    )
    allocations = []

    def allocate(provider, *, service, country):
        assert provider.api_key == "fixture-key"
        assert provider.proxies == {"http": config.proxy, "https": config.proxy}
        allocations.append((service, country))
        return SmsActivation(activation_id="fixture", phone_number="+15551234567")

    monkeypatch.setattr(HeroSmsProvider, "get_number", allocate)
    monkeypatch.setattr(HeroSmsProvider, "cancel", lambda _self, _activation_id: True)
    callback, cleanup = config.phone_callbacks(ctx)
    assert callback.provider is None
    assert allocations == []
    try:
        assert callback() == "+15551234567"
        assert allocations == [("fixture", "52")]
    finally:
        cleanup()
