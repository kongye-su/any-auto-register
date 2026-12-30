from copy import deepcopy
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlmodel import Session

from api.provider_settings import router
from app.providers.provider_settings import ProviderSettingsService
from db.database import ProviderSettingModel, engine, init_db
from db import provider_definitions_repository as definitions_module
from db.provider_definitions_repository import ProviderDefinitionsRepository
from db.provider_settings_repository import ProviderSettingsRepository


APP_KEY_FIELD = "instant_mail_app_key"
DEFAULT_APP_KEY = "fixture-app-key"


@pytest.fixture
def instant_mail_definition(monkeypatch):
    seeds = deepcopy(definitions_module._BUILTIN_DEFINITIONS)
    seed = next(item for item in seeds if item["provider_key"] == "instant_mail")
    field = next(item for item in seed["fields"] if item["key"] == APP_KEY_FIELD)
    field["default_value"] = DEFAULT_APP_KEY
    monkeypatch.setattr(definitions_module, "_BUILTIN_DEFINITIONS", seeds)
    repository = ProviderDefinitionsRepository()
    repository.ensure_seeded()
    return repository.get_by_key("mailbox", "instant_mail")


def persist_setting(definition_id, auth):
    item = ProviderSettingModel(
        definition_id=definition_id, enabled=True,
    )
    item.set_config({"instant_mail_domain": "HD::gmail10p.com"})
    item.set_auth(auth)
    with Session(engine) as session:
        session.add(item)
        session.commit()


@pytest.mark.parametrize("auth", [{}, {APP_KEY_FIELD: ""}])
def test_existing_empty_settings_return_defaults_without_requiring_save(instant_mail_definition, auth):
    persist_setting(instant_mail_definition.id, auth)

    items = ProviderSettingsService().list_settings("mailbox")
    assert items[0]["auth"][APP_KEY_FIELD] == DEFAULT_APP_KEY
    assert items[0]["auth_preview"][APP_KEY_FIELD]
    assert APP_KEY_FIELD not in items[0]["config"]
    persisted = ProviderSettingsRepository().get_by_key("mailbox", "instant_mail")
    assert persisted.get_auth() == auth


@pytest.mark.parametrize("auth", [{}, {APP_KEY_FIELD: ""}])
def test_save_persists_auth_defaults_instead_of_empty_values(instant_mail_definition, auth):
    result = ProviderSettingsService().save_setting({
        "definition_id": instant_mail_definition.id, "auth": auth,
    })

    persisted = ProviderSettingsRepository().get_by_key("mailbox", "instant_mail")
    assert persisted.get_auth()[APP_KEY_FIELD] == DEFAULT_APP_KEY
    assert APP_KEY_FIELD not in persisted.get_config()
    assert result["item"]["auth"][APP_KEY_FIELD] == DEFAULT_APP_KEY


def test_runtime_empty_values_do_not_override_defaults(instant_mail_definition):
    persist_setting(instant_mail_definition.id, {APP_KEY_FIELD: ""})
    repository = ProviderSettingsRepository()

    resolved = repository.resolve_runtime_settings("mailbox", "instant_mail")
    assert resolved[APP_KEY_FIELD] == DEFAULT_APP_KEY
    resolved = repository.resolve_runtime_settings("mailbox", "instant_mail", {APP_KEY_FIELD: ""})
    assert resolved[APP_KEY_FIELD] == DEFAULT_APP_KEY
    assert resolved["instant_mail_domain"] == "HD::gmail10p.com"


def test_custom_key_is_preserved_in_settings_and_runtime(instant_mail_definition):
    custom_key = "fixture-custom-key"
    ProviderSettingsService().save_setting({
        "definition_id": instant_mail_definition.id,
        "auth": {APP_KEY_FIELD: custom_key},
    })

    assert ProviderSettingsService().list_settings("mailbox")[0]["auth"][APP_KEY_FIELD] == custom_key
    resolved = ProviderSettingsRepository().resolve_runtime_settings("mailbox", "instant_mail")
    assert resolved[APP_KEY_FIELD] == custom_key
    resolved = ProviderSettingsRepository().resolve_runtime_settings(
        "mailbox", "instant_mail", {APP_KEY_FIELD: "fixture-override-key"},
    )
    assert resolved[APP_KEY_FIELD] == "fixture-override-key"


@pytest.mark.parametrize(("provider_type", "provider_key", "keys"), [
    ("captcha", "yescaptcha_api", ["yescaptcha_key"]),
    ("captcha", "twocaptcha_api", ["twocaptcha_key"]),
    ("sms", "sms_activate_api", ["sms_activate_api_key"]),
    ("proxy", "api_extract", ["proxy_username", "proxy_password"]),
])
def test_save_routes_marked_fields_to_auth(provider_type, provider_key, keys):
    definitions = ProviderDefinitionsRepository()
    definitions.ensure_seeded()
    definition = definitions.get_by_key(provider_type, provider_key)
    values = dict.fromkeys(keys, "fixture-value")
    app = FastAPI()
    app.include_router(router, prefix="/api")

    with TestClient(app) as client:
        response = client.put("/api/provider-settings", json={
            "definition_id": definition.id,
            "config": values,
        })
        assert response.status_code == 200
        item = response.json()["item"]
        assert item["definition_id"] == definition.id
        assert item["provider_type"] == provider_type
        assert item["provider_key"] == provider_key
        persisted = ProviderSettingsRepository().get_by_key(provider_type, provider_key)
        assert persisted.get_auth() == values
        assert not set(keys).intersection(persisted.get_config())
        assert client.delete(f"/api/provider-settings/{definition.id}").status_code == 200


@pytest.mark.parametrize("app_key", ["", "fixture-custom-key"])
def test_startup_refreshes_old_definition_and_exposes_default_for_existing_setting(
    instant_mail_definition, app_key,
):
    definition_id = instant_mail_definition.id
    fields = instant_mail_definition.get_fields()
    next(field for field in fields if field["key"] == APP_KEY_FIELD).pop("default_value")
    instant_mail_definition.set_fields(fields)
    with Session(engine) as session:
        session.add(instant_mail_definition)
        session.commit()
    persist_setting(definition_id, {APP_KEY_FIELD: app_key})

    init_db()
    ProviderDefinitionsRepository().ensure_seeded()

    definition = ProviderDefinitionsRepository().get_by_key("mailbox", "instant_mail")
    field = next(field for field in definition.get_fields() if field["key"] == APP_KEY_FIELD)
    assert field["default_value"] == DEFAULT_APP_KEY
    app = FastAPI()
    app.include_router(router, prefix="/api")
    with TestClient(app) as client:
        response = client.get("/api/provider-settings", params={"provider_type": "mailbox"})
    assert response.status_code == 200
    assert response.json()[0]["auth"][APP_KEY_FIELD] == (app_key or DEFAULT_APP_KEY)


@pytest.mark.parametrize("domain, path", [("HD::gmail10p.com", "/email"), ("HD_GMAIL::gmail.com", "/g-mail")])
def test_provider_test_uses_default_key_for_hd_without_saved_configuration(
    instant_mail_definition, monkeypatch, domain, path,
):
    calls = []

    def request(method, url, **kwargs):
        calls.append((method, url, kwargs))
        return SimpleNamespace(
            ok=True, status_code=200, text="",
            json=lambda: {"email": "fixture@example.test", "id": "fixture-token"},
        )

    monkeypatch.setattr("requests.request", request)
    app = FastAPI()
    app.include_router(router, prefix="/api")
    with TestClient(app) as client:
        response = client.post("/api/provider-settings/test", json={
            "provider_type": "mailbox", "provider_key": "instant_mail",
            "config": {"instant_mail_domain": domain}, "auth": {APP_KEY_FIELD: ""},
        })

    assert response.status_code == 200
    assert response.json()["ok"] is True
    assert calls[0][1].endswith(path)
    assert calls[0][2]["headers"]["x-app-key"] == DEFAULT_APP_KEY
