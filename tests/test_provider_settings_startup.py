from __future__ import annotations

from core.db import init_db
from infrastructure.provider_definitions_repository import ProviderDefinitionsRepository
from infrastructure.provider_settings_repository import ProviderSettingsRepository


def test_init_db_preserves_empty_free_mailbox_provider_setting():
    ProviderDefinitionsRepository().ensure_seeded()
    repo = ProviderSettingsRepository()
    repo.save(
        setting_id=None,
        provider_type="mailbox",
        provider_key="tempmail_lol_api",
        display_name="TempMail.lol",
        auth_mode="",
        enabled=True,
        is_default=True,
        config={},
        auth={},
        metadata={},
    )

    init_db()

    persisted = ProviderSettingsRepository().get_by_key("mailbox", "tempmail_lol_api")
    assert persisted is not None
    assert persisted.enabled is True
    assert persisted.is_default is True


def test_init_db_still_removes_empty_configurable_provider_setting_even_when_default():
    ProviderDefinitionsRepository().ensure_seeded()
    repo = ProviderSettingsRepository()
    repo.save(
        setting_id=None,
        provider_type="mailbox",
        provider_key="cfworker_admin_api",
        display_name="CF Worker",
        auth_mode="token",
        enabled=True,
        is_default=True,
        config={},
        auth={},
        metadata={},
    )

    init_db()

    assert ProviderSettingsRepository().get_by_key("mailbox", "cfworker_admin_api") is None
