from __future__ import annotations

import pytest

from db.database import init_db
from db.provider_definitions_repository import ProviderDefinitionsRepository
from db.provider_settings_repository import ProviderSettingsRepository


@pytest.mark.parametrize("provider_key", ["tempmail_lol_api", "cfworker_admin_api"])
def test_init_db_preserves_saved_empty_settings(provider_key):
    definitions = ProviderDefinitionsRepository()
    definitions.ensure_seeded()
    definition = definitions.get_by_key("mailbox", provider_key)
    repo = ProviderSettingsRepository()
    repo.save(
        definition_id=definition.id,
        display_name=definition.label,
        enabled=True,
        is_default=True,
        config={},
        auth={},
    )

    init_db()
    definitions.ensure_seeded()

    persisted = repo.get_by_key("mailbox", provider_key)
    assert persisted.definition_id == definition.id
    assert persisted.enabled is True
    assert persisted.is_default is True

    assert definitions.delete(definition.id)
    assert repo.get_by_key("mailbox", provider_key) is None
