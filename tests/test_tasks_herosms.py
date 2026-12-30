from __future__ import annotations

from infrastructure.provider_factory import resolve_sms_provider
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

    definition, settings = resolve_sms_provider({})

    assert definition.provider_key == "herosms"
    assert settings["herosms_api_key"] == "hero123"
    assert settings["sms_service"] == "dr"


def test_resolve_sms_provider_for_task_allows_inline_override():
    ProviderDefinitionsRepository().ensure_seeded()
    definition, settings = resolve_sms_provider({
        "sms_provider": "herosms",
        "herosms_api_key": "inline",
        "sms_country": "52",
    })

    assert definition.provider_key == "herosms"
    assert settings["herosms_api_key"] == "inline"
    assert settings["sms_country"] == "52"
