from __future__ import annotations

from application.task_handlers.register import _resolve_sms_provider_for_task
from infrastructure.provider_definitions_repository import ProviderDefinitionsRepository
from infrastructure.provider_settings_repository import ProviderSettingsRepository


def test_resolve_sms_provider_for_task_uses_saved_herosms_default():
    definitions = ProviderDefinitionsRepository()
    definitions.ensure_seeded()
    definition = definitions.get_by_key("sms", "herosms")
    repo = ProviderSettingsRepository()
    repo.save(
        definition_id=definition.id,
        display_name="HeroSMS",
        enabled=True,
        is_default=True,
        config={
            "sms_service": "dr",
            "sms_country": "187",
            "register_phone_extra_max": "3",
        },
        auth={"herosms_api_key": "hero123"},
    )

    provider_key, settings = _resolve_sms_provider_for_task({})

    assert provider_key == "herosms"
    assert settings["herosms_api_key"] == "hero123"
    assert settings["sms_service"] == "dr"


def test_resolve_sms_provider_for_task_allows_inline_override():
    provider_key, settings = _resolve_sms_provider_for_task({
        "sms_provider": "herosms",
        "herosms_api_key": "inline",
        "sms_country": "52",
    })

    assert provider_key == "herosms"
    assert settings["herosms_api_key"] == "inline"
    assert settings["sms_country"] == "52"
