import inspect

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session

import main
from api import provider_workbench
from app.providers import provider_service
from db.database import AccountModel, AccountProviderResourceModel, ProviderDefinitionModel, ProviderSessionModel, engine
from db.provider_sessions_repository import ProviderSessionsRepository
from db.provider_settings_repository import ProviderSettingsRepository


@pytest.fixture(autouse=True)
def clear_cache(monkeypatch):
    monkeypatch.delenv("APP_PASSWORD", raising=False)
    with provider_service._lock:
        provider_service._cache.clear()


@pytest.fixture
def http():
    return TestClient(main.app)


def setup_provider(kind, key):
    with Session(engine, expire_on_commit=False) as session:
        definition = ProviderDefinitionModel(
            provider_type=kind, provider_key=key, label=key, description=f"{key} description", driver_type="fake",
        )
        session.add(definition)
        session.commit()
        session.refresh(definition)
    ProviderSettingsRepository().save(
        definition_id=definition.id, display_name=key, enabled=True, is_default=True, config={}, auth={},
    )
    return definition


class Mailbox:
    def __init__(self):
        self.ids = {"old"}
        self.before = []
        self.accounts = []

    def acquire_mailbox(self):
        return type("Account", (), {"email": "box@example.test", "external_id": "external-box", "extra": {"mailbox_provider_key": "mailbox-one"}})()

    def get_current_ids(self, account):
        return set(self.ids)

    def wait_for_code(self, account, **kwargs):
        self.before.append(set(kwargs["before_ids"]))
        self.accounts.append(account)
        return "123456"

    def wait_for_link(self, account, **kwargs):
        raise NotImplementedError()


class Sms:
    def get_number(self, **kwargs):
        return type("Activation", (), {"activation_id": "sms-external", "phone_number": "+100", "country": "US", "metadata": {}})()

    def get_code(self, external_id, **kwargs):
        return "654321"

    def report_success(self, external_id):
        self.completed = external_id

    def cancel(self, external_id):
        self.cancelled = external_id


def test_sync_admin_auth_and_public_provider_metadata(http, monkeypatch):
    setup_provider("mailbox", "wb-mail")
    setup_provider("sms", "wb-sms")
    endpoints = [route for route in provider_workbench.router.routes]
    assert all(not inspect.iscoroutinefunction(route.endpoint) for route in endpoints)
    routes = {(route.path, method) for route in endpoints for method in route.methods}
    assert ("/provider-workbench/mailbox/allocate", "POST") not in routes
    assert ("/provider-workbench/sms/rent", "POST") not in routes
    assert ("/provider-workbench/sms/cancel", "POST") not in routes
    assert ("/provider-workbench/sms/activations", "DELETE") in routes
    schema = http.get("/openapi.json").json()
    assert "requestBody" in schema["paths"]["/api/provider-workbench/sms/activations"]["delete"]
    monkeypatch.setenv("APP_PASSWORD", "secret")
    assert http.get("/api/provider-workbench/providers").status_code == 401
    login = http.post("/api/auth/session", json={"password": "secret"})
    response = http.get("/api/provider-workbench/providers", cookies=login.cookies)
    assert response.status_code == 200
    assert {item["provider_key"] for item in response.json()["mailbox"]} == {"wb-mail"}
    assert {item["provider_key"] for item in response.json()["sms"]} == {"wb-sms"}
    assert "auth" not in response.text and "credentials" not in response.text
    assert http.get("/api/provider-workbench/providers", headers={"X-API-Key": "irrelevant"}, cookies=login.cookies).status_code == 200


def test_resource_search_and_secret_redaction(http):
    with Session(engine, expire_on_commit=False) as session:
        account = AccountModel(platform="test-platform", email="saved@example.test", password="pw")
        session.add(account)
        session.commit()
        session.refresh(account)
        row = AccountProviderResourceModel(
            account_id=account.id, provider_type="mailbox", provider_key="search-key",
            resource_id="search-token", resource_value="resource@example.test", credentials_json='{"secret":"dont-return"}',
        )
        session.add(row)
        session.commit()
    response = http.get("/api/provider-workbench/account-resources", params={"q": "SEARCH-TOKEN"})
    assert response.status_code == 200
    payload = response.json()
    assert payload["total"] == 1 and payload["items"][0]["account_email"] == "saved@example.test"
    assert "credentials_json" not in response.text and "dont-return" not in response.text


def test_mailbox_allocate_session_saved_resource_external_and_ignore_existing(http, monkeypatch):
    setup_provider("mailbox", "wb-mail-ops")
    mailbox = Mailbox()
    monkeypatch.setattr(provider_service.provider_factory, "create_saved_mailbox", lambda key: mailbox)
    monkeypatch.setattr(provider_service.provider_factory, "create_mailbox", lambda key: mailbox)
    allocated = http.post("/api/provider-workbench/mailbox/accounts", json={"provider_key": "wb-mail-ops"})
    assert allocated.status_code == 201
    assert http.post("/api/provider-workbench/mailbox/allocate", json={}).status_code in (404, 405)
    result = allocated.json()
    row = ProviderSessionsRepository().get(result["session_id"])
    assert result["mailbox_id"] == result["session_id"] and result["external_id"] == "external-box"
    assert row.api_key_id is None and row.provider_type == "mailbox"
    first = http.post("/api/provider-workbench/mailbox/wait-code", json={"session_id": row.id})
    assert first.json()["email"] == "box@example.test" and mailbox.before[-1] == {"old"}
    mailbox.ids = {"old", "new"}
    http.post("/api/provider-workbench/mailbox/wait-code", json={"session_id": row.id})
    assert mailbox.before[-1] == {"old", "new"}
    assert set(ProviderSessionsRepository().get(row.id).get_context()["before_ids"]) == {"old", "new"}
    mailbox.ids = {"already-here"}
    http.post("/api/provider-workbench/mailbox/wait-code", json={"session_id": row.id, "ignore_existing": False})
    assert mailbox.before[-1] == set()

    with Session(engine, expire_on_commit=False) as session:
        account = AccountModel(platform="saved-platform", email="fallback@example.test", password="pw")
        session.add(account)
        session.commit()
        session.refresh(account)
        resource = AccountProviderResourceModel(account_id=account.id, provider_type="mailbox", provider_key="wb-mail-ops",
            resource_id="saved-id", resource_value="")
        resource.set_credentials({"mailbox_provider_key": "wb-mail-ops", "auth": {"session_token": "credential-value"}})
        session.add(resource)
        session.commit()
        session.refresh(resource)
        resource_id = resource.id
    saved = http.post("/api/provider-workbench/mailbox/wait-code", json={"account_resource_id": resource_id})
    assert saved.status_code == 200 and saved.json()["email"] == "fallback@example.test"
    assert mailbox.accounts[-1].extra == {"mailbox_provider_key": "wb-mail-ops", "auth": {"session_token": "credential-value"}}
    direct = http.post("/api/provider-workbench/mailbox/wait-code", json={"provider_key": "wb-mail-ops", "email": "direct@example.test", "external_id": "direct-id"})
    assert direct.status_code == 200 and direct.json()["session_id"] is None
    unsupported = http.post("/api/provider-workbench/mailbox/wait-link", json={"session_id": row.id})
    assert unsupported.status_code == 501
    assert http.post("/api/provider-workbench/mailbox/wait-code", json={}).status_code == 400
    assert http.post("/api/provider-workbench/mailbox/wait-code", json={"session_id": row.id, "email": "other"}).status_code == 400


def test_sms_session_and_external_lifecycle(http, monkeypatch):
    setup_provider("sms", "wb-sms-ops")
    sms = Sms()
    monkeypatch.setattr(provider_service.provider_factory, "create_configured_provider", lambda *args: sms)
    response = http.post("/api/provider-workbench/sms/activations", json={"service": "test", "provider_key": "wb-sms-ops"})
    assert response.status_code == 201
    rented = response.json()
    assert http.post("/api/provider-workbench/sms/rent", json={}).status_code in (404, 405)
    row = ProviderSessionsRepository().get(rented["session_id"])
    assert rented["external_id"] == "sms-external" and row.api_key_id is None
    assert http.post("/api/provider-workbench/sms/wait-code", json={"session_id": row.id}).json()["code"] == "654321"
    assert ProviderSessionsRepository().get(row.id).get_result() == {"code": "654321"}
    assert http.post("/api/provider-workbench/sms/complete", json={"session_id": row.id}).json()["external_id"] == "sms-external"
    completed = ProviderSessionsRepository().get(row.id)
    assert completed.status == "completed" and completed.closed_at and sms.completed == "sms-external"
    response = http.post("/api/provider-workbench/sms/activations", json={"service": "test", "provider_key": "wb-sms-ops"})
    assert response.status_code == 201
    rented = response.json()
    assert http.request("DELETE", "/api/provider-workbench/sms/activations", json={"session_id": rented["session_id"]}).status_code == 200
    assert http.post("/api/provider-workbench/sms/cancel", json={}).status_code in (404, 405)
    cancelled = ProviderSessionsRepository().get(rented["session_id"])
    assert cancelled.status == "cancelled" and cancelled.closed_at and sms.cancelled == "sms-external"
    direct = {"provider_key": "wb-sms-ops", "external_id": "outside-id"}
    assert http.post("/api/provider-workbench/sms/wait-code", json=direct).json()["external_id"] == "outside-id"
    assert http.post("/api/provider-workbench/sms/complete", json=direct).json()["session_id"] is None
    assert http.request("DELETE", "/api/provider-workbench/sms/activations", json=direct).json()["ok"] is True
    assert http.post("/api/provider-workbench/sms/wait-code", json={}).status_code == 400
    assert http.post("/api/provider-workbench/sms/complete", json={**direct, "session_id": "x"}).status_code == 400
    monkeypatch.setattr(sms, "get_code", lambda *args, **kwargs: (_ for _ in ()).throw(TimeoutError()))
    assert http.post("/api/provider-workbench/sms/wait-code", json=direct).status_code == 504


def test_workbench_providers_report_direct_fields_by_driver(http):
    def add_mailbox(key, driver_type):
        definition = ProviderDefinitionModel(provider_type="mailbox", provider_key=key, label=key, description=key, driver_type=driver_type)
        with Session(engine, expire_on_commit=False) as session:
            session.add(definition)
            session.commit()
            session.refresh(definition)
        ProviderSettingsRepository().save(definition_id=definition.id, display_name=key, enabled=True, is_default=False, config={}, auth={})

    add_mailbox("cf-box", "cfworker_admin_api")
    add_mailbox("moe-box", "moemail_api")
    add_mailbox("im-io", "instant_mail_api")
    add_mailbox("generic-box", "generic_http_mailbox")
    items = {item["provider_key"]: item for item in http.get("/api/provider-workbench/providers").json()["mailbox"]}
    assert items["cf-box"]["direct_fields"] == ["email"]
    assert "external_id_label" not in items["cf-box"]
    assert items["moe-box"]["direct_fields"] == ["external_id"]
    assert items["moe-box"]["external_id_label"] == "邮箱 ID"
    assert items["im-io"]["direct_fields"] == ["email", "external_id"]
    assert items["im-io"]["external_id_label"]
    assert items["generic-box"]["direct_fields"] == ["email", "external_id"]
