from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from api.provider_definitions import router as definitions_router
from api.provider_settings import router as settings_router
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


def test_provider_definitions_and_settings_use_path_ids(client):
    definitions = "/api/provider-definitions"
    settings = "/api/provider-settings"
    drivers = client.get(f"{definitions}/drivers", params={"provider_type": "mailbox"})
    assert drivers.status_code == 200
    driver = next(item for item in drivers.json() if item["provider_key"] == "instant_mail")
    payload = {
        "provider_type": "mailbox", "provider_key": "custom_fixture", "label": "Fixture",
        "driver_type": driver["driver_type"], "metadata": {"nested": [1, True]},
    }
    created = client.post(definitions, json=payload)
    assert created.status_code == 201
    definition = created.json()["item"]
    assert definition["fields"] == driver["fields"]
    definition_id = definition["id"]
    updated = client.put(f"{definitions}/{definition_id}", json={**payload, "id": -1, "label": "Updated"})
    assert updated.status_code == 200
    assert updated.json() == {"ok": True, "item": {**definition, "label": "Updated"}}
    assert client.put(f"{definitions}/0", json=payload).status_code == 422

    created = client.post(settings, json={"definition_id": definition_id, "display_name": "First"})
    assert created.status_code == 201
    updated = client.put(f"{settings}/{definition_id}", json={"definition_id": -1, "display_name": "Second"})
    assert updated.status_code == 200
    assert updated.json()["item"] == {**created.json()["item"], "display_name": "Second"}
    assert client.get(settings, params={"provider_type": "mailbox"}).json() == [updated.json()["item"]]
    assert client.delete(f"{settings}/{definition_id}").status_code == 200
    assert client.delete(f"{definitions}/{definition_id}").status_code == 200
    assert client.put(f"{definitions}/{definition_id}", json=payload).status_code == 404


def test_provider_definition_async_urls(client):
    urls = {}
    for provider_type in ("mailbox", "sms"):
        response = client.get("/api/provider-definitions", params={"provider_type": provider_type})
        assert response.status_code == 200
        for item in response.json():
            urls.update({field["key"]: field["asyncUrl"] for field in item["fields"] if "asyncUrl" in field})
    assert urls["instant_mail_domain"] == "/providers/mailbox/instant-mail/domains"
    for provider in ("herosms", "smsbower"):
        assert urls[f"{provider}_default_country"] == f"/providers/sms/{provider}/countries"
        assert urls[f"{provider}_default_service"] == f"/providers/sms/{provider}/services"


def test_legacy_provider_routes_are_removed():
    app = FastAPI()
    app.include_router(definitions_router, prefix="/api")
    app.include_router(settings_router, prefix="/api")
    with TestClient(app) as client:
        assert client.put("/api/provider-definitions").status_code == 405
        assert client.put("/api/provider-settings").status_code == 405
        assert client.post("/api/provider-settings/test").status_code in (404, 405)
        assert client.get("/api/provider-settings/instant-mail-domains").status_code in (404, 405)
