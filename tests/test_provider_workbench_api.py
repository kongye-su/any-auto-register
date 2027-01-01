import inspect
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session

import main
from api import provider_workbench
from app.providers import provider_service
from db.database import AccountModel, AccountProviderResourceModel, ProviderDefinitionModel, as_utc, engine
from db.provider_sessions_repository import ProviderSessionsRepository
from db.provider_settings_repository import ProviderSettingsRepository
from providers.mailbox.base import (
    MailboxAccount, MailboxContextError, MailboxMessageDetail, MailboxMessageNotFoundError,
    MailboxMessagePage, MailboxMessageSummary,
)
from providers.mailbox.moemail import MoeMailMailbox


MAILBOX = "/api/provider-workbench/mailbox"


@pytest.fixture(autouse=True)
def clear_cache(monkeypatch):
    monkeypatch.delenv("APP_PASSWORD", raising=False)
    with provider_service._lock:
        provider_service._cache.clear()


@pytest.fixture
def http():
    return TestClient(main.app)


def setup_provider(kind, key, driver_type="fake"):
    with Session(engine, expire_on_commit=False) as session:
        definition = ProviderDefinitionModel(
            provider_type=kind, provider_key=key, label=key, description=f"{key} description", driver_type=driver_type,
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
        self.list_calls = []
        self.detail_calls = []

    def acquire_mailbox(self):
        return MailboxAccount("box@example.test", "external-box")

    def get_current_ids(self, account):
        return {"old"}

    def list_messages(self, account, *, limit, cursor):
        self.list_calls.append((account, limit, cursor))
        if cursor == "page-2":
            return MailboxMessagePage(is_complete=False)
        if account.external_id == "saved-id":
            assert account.extra["auth"]["session_token"] == "saved-session-token"
            account.extra["auth"]["session_token"] = "refreshed-resource-token"
        return MailboxMessagePage(
            items=[MailboxMessageSummary("msg-1", "Hello", "sender@example.test", "2026-01-02T03:04:05Z", "Preview")],
            has_more=True, next_cursor="page-2", is_complete=False,
        )

    def get_message(self, account, message_id):
        self.detail_calls.append((account, message_id))
        if message_id != "msg-1":
            raise MailboxMessageNotFoundError(message_id)
        account.extra.setdefault("auth", {})["session_token"] = "detail-session-token"
        return MailboxMessageDetail(
            "msg-1", "Hello", "sender@example.test", "2026-01-02T03:04:05Z", "Preview",
            to="recipient@example.test", body_text="plain body", body_html="<p>HTML body</p>",
            metadata={"internal": True},
        )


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


def test_removed_mailbox_wait_routes(http):
    paths = http.get("/api/openapi.json").json()["paths"]
    for action in ("wait-code", "wait-link"):
        path = f"{MAILBOX}/{action}"
        assert path not in paths
        assert http.post(path, json={}).status_code == 404


def test_mailbox_allocate_list_and_detail_by_session(http, monkeypatch):
    key = "wb-mail-ops"
    setup_provider("mailbox", key)
    mailbox = Mailbox()
    monkeypatch.setattr(provider_service.provider_factory, "create_saved_mailbox", lambda key: mailbox)
    allocated = http.post(f"{MAILBOX}/accounts", json={"provider_key": key})
    assert allocated.status_code == 201
    result = allocated.json()
    repo = ProviderSessionsRepository()
    row = repo.get(result["session_id"])
    assert result["mailbox_id"] == result["session_id"] and result["external_id"] == "external-box"
    assert row.api_key_id is None and row.provider_type == "mailbox"
    provider_service._cache.clear()
    target = {"session_id": row.id}
    summary = {
        "id": "msg-1", "subject": "Hello", "sender": "sender@example.test",
        "received_at": "2026-01-02T03:04:05Z", "preview": "Preview",
    }
    first = http.post(f"{MAILBOX}/messages", json={**target, "limit": 1})
    assert first.status_code == 200
    assert first.json() == {
        "items": [summary], "has_more": True, "next_cursor": "page-2", "is_complete": False,
        "session_id": row.id, "provider_key": key, "email": "box@example.test",
    }
    assert len(mailbox.list_calls) == 1 and mailbox.list_calls[0][1:] == (1, None)
    second = http.post(f"{MAILBOX}/messages", json={**target, "cursor": first.json()["next_cursor"]})
    assert second.status_code == 200
    assert second.json() == {**first.json(), "items": [], "has_more": False, "next_cursor": None}
    assert len(mailbox.list_calls) == 2 and mailbox.list_calls[1][1:] == (20, "page-2")
    assert mailbox.detail_calls == []

    detail = http.post(f"{MAILBOX}/messages/detail", json={**target, "message_id": "msg-1"})
    assert detail.status_code == 200
    assert detail.json() == {
        **summary, "to": "recipient@example.test", "body_text": "plain body", "body_html": "<p>HTML body</p>",
    }
    assert len(mailbox.list_calls) == 2
    assert [message_id for _, message_id in mailbox.detail_calls] == ["msg-1"]
    assert repo.get(row.id).get_context() == {
        "extra": {"mailbox_provider_key": key, "auth": {"session_token": "detail-session-token"}},
        "before_ids": ["old"],
    }


def test_mailbox_list_by_saved_resource_and_direct_target(http, monkeypatch):
    key = "wb-mail-ops"
    setup_provider("mailbox", key)
    mailbox = Mailbox()
    monkeypatch.setattr(provider_service.provider_factory, "create_saved_mailbox", lambda key: mailbox)

    with Session(engine, expire_on_commit=False) as session:
        account = AccountModel(platform="saved-platform", email="fallback@example.test", password="pw")
        session.add(account)
        session.commit()
        session.refresh(account)
        resource = AccountProviderResourceModel(account_id=account.id, provider_type="mailbox", provider_key=key,
            resource_id="saved-id", resource_value="")
        resource.set_credentials({"mailbox_provider_key": key, "auth": {"session_token": "saved-session-token"}})
        session.add(resource)
        session.commit()
        session.refresh(resource)
        resource_id = resource.id
    saved = http.post(f"{MAILBOX}/messages", json={"account_resource_id": resource_id})
    assert saved.status_code == 200 and saved.json()["email"] == "fallback@example.test"
    assert saved.json()["session_id"] is None and saved.json()["provider_key"] == key
    assert "session_token" not in saved.text and "refreshed-resource-token" not in saved.text
    with Session(engine) as session:
        assert session.get(AccountProviderResourceModel, resource_id).get_credentials() == {
            "mailbox_provider_key": key, "auth": {"session_token": "refreshed-resource-token"},
        }
    direct = http.post(f"{MAILBOX}/messages", json={"provider_key": key, "email": "direct@example.test", "external_id": "direct-id"})
    assert direct.status_code == 200 and direct.json()["session_id"] is None
    assert direct.json()["email"] == "direct@example.test" and direct.json()["provider_key"] == key
    assert mailbox.list_calls[-1][0] == MailboxAccount("direct@example.test", "direct-id", {"mailbox_provider_key": key})


@pytest.mark.parametrize("auth", ["ok", "missing", "rejected"])
def test_mailbox_bind_logs_in_without_acquiring_or_reading(http, monkeypatch, auth):
    key = "wb-bind"
    setup_provider("mailbox", key, "moemail_api")
    credentials = {} if auth == "missing" else {"username": "fixture-user", "password": "fixture-password"}
    mailbox = MoeMailMailbox("https://mail.example.test", **credentials)
    login_calls = []

    def login(username, password):
        login_calls.append((username, password))
        if auth == "rejected":
            raise RuntimeError(password)
        return "test-auth-cookie"

    def unexpected_call(*args, **kwargs):
        pytest.fail("Binding must only initialize read authentication")

    monkeypatch.setattr(mailbox, "_login", login)
    for method in ("acquire_mailbox", "get_current_ids", "list_messages", "get_message", "_register_and_login"):
        monkeypatch.setattr(mailbox, method, unexpected_call)
    monkeypatch.setattr(provider_service.provider_factory, "create_saved_mailbox", lambda key: mailbox)
    response = http.post(f"{MAILBOX}/sessions", json={"provider_key": key, "external_id": "existing-inbox"})
    repo = ProviderSessionsRepository()
    assert login_calls == ([("fixture-user", "fixture-password")] if credentials else [])
    assert "test-auth-cookie" not in response.text and "fixture-password" not in response.text
    if auth != "ok":
        assert response.status_code == 502
        assert not repo.list(provider_type="mailbox")[1]
        assert not provider_service._cache
        return

    assert response.status_code == 201
    result = response.json()
    handle = result["session_id"]
    assert result == {
        "mailbox_id": handle, "session_id": handle, "provider_key": key,
        "email": "", "external_id": "existing-inbox", "expires_at": result["expires_at"],
    }
    row = repo.get(handle)
    assert row.api_key_id is None and row.provider_type == "mailbox" and row.external_id == "existing-inbox"
    assert row.resource_value == "" and row.provider_key == key
    ttl = as_utc(row.expires_at) - as_utc(row.created_at)
    assert timedelta(seconds=1799) <= ttl <= timedelta(minutes=30)
    assert row.get_context() == {
        "extra": {"mailbox_provider_key": key, "auth": {"session_token": "test-auth-cookie"}}, "before_ids": [],
    }
    assert handle in provider_service._cache


@pytest.mark.parametrize(("driver", "fields"), [
    ("generic_http_mailbox", {"email": "box@example.test"}),
    ("generic_http_mailbox", {"external_id": "existing-inbox"}),
    ("freemail_api", {"external_id": "existing-inbox"}),
    ("moemail_api", {"email": "box@example.test"}),
    ("instant_mail_api", {}),
])
def test_required_mailbox_direct_fields(http, driver, fields):
    setup_provider("mailbox", "wb-required", driver)
    target = {"provider_key": "wb-required", **fields}
    assert http.post(f"{MAILBOX}/sessions", json=target).status_code == 400
    assert http.post(f"{MAILBOX}/messages", json=target).status_code == 400
    assert http.post(f"{MAILBOX}/messages/detail", json={**target, "message_id": "msg-1"}).status_code == 400


def test_instant_mail_direct_by_email_only(http, monkeypatch):
    setup_provider("mailbox", "wb-instant", "instant_mail_api")
    mailbox = Mailbox()
    monkeypatch.setattr(provider_service.provider_factory, "create_saved_mailbox", lambda key: mailbox)
    target = {"provider_key": "wb-instant", "email": "box@temp-mail.io"}
    assert http.post(f"{MAILBOX}/sessions", json=target).status_code == 201
    assert http.post(f"{MAILBOX}/messages", json=target).status_code == 200
    assert mailbox.list_calls[0][0].external_id == ""


@pytest.mark.parametrize("payload", [
    {}, {"email": "box@example.test"}, {"session_id": "mbx_1", "email": "box@example.test"},
    {"session_id": "mbx_1", "account_resource_id": 1},
    {"account_resource_id": 1, "provider_key": "direct"},
    {"account_resource_id": "1"}, {"session_id": "mbx_1", "auth": {}},
    *({"session_id": "mbx_1", "limit": limit} for limit in (0, 101, 2.5, True, "20")),
])
def test_mailbox_list_rejects_invalid_targets_and_limits(http, payload):
    assert http.post(f"{MAILBOX}/messages", json=payload).status_code == 400


@pytest.mark.parametrize(("error", "status"), [
    (MailboxContextError, 404), (NotImplementedError, 501), (RuntimeError, 502), (TimeoutError, 504),
])
def test_mailbox_reads_report_upstream_errors(http, monkeypatch, error, status):
    setup_provider("mailbox", "wb-failing", "freemail_api")
    mailbox = Mailbox()

    def fail(*args, **kwargs):
        raise error("upstream-only-message")

    monkeypatch.setattr(mailbox, "list_messages", fail)
    monkeypatch.setattr(mailbox, "get_message", fail)
    monkeypatch.setattr(provider_service.provider_factory, "create_saved_mailbox", lambda key: mailbox)
    target = {"provider_key": "wb-failing", "email": "box@example.test"}
    for path, payload in (("messages", target), ("messages/detail", {**target, "message_id": "msg-1"})):
        response = http.post(f"{MAILBOX}/{path}", json=payload)
        assert response.status_code == status and "upstream-only-message" not in response.text


def test_mailbox_missing_targets_and_message_have_distinct_errors(http, monkeypatch):
    key = "wb-missing"
    setup_provider("mailbox", key, "freemail_api")
    mailbox = Mailbox()
    monkeypatch.setattr(provider_service.provider_factory, "create_saved_mailbox", lambda key: mailbox)
    direct = {"provider_key": key, "email": "box@example.test"}
    for target, message in (
        ({"session_id": "missing"}, "Provider handle not found"),
        ({"account_resource_id": 123}, "Mailbox account resource not found"),
        (direct, "Mailbox message not found"),
    ):
        response = http.post(f"{MAILBOX}/messages/detail", json={**target, "message_id": "missing"})
        assert response.status_code == 404 and response.json() == {"detail": message}
    assert http.post(f"{MAILBOX}/messages/detail", json={**direct, "message_id": " "}).status_code == 400
    handle = http.post(f"{MAILBOX}/sessions", json=direct).json()["session_id"]
    monkeypatch.setattr(provider_service, "_now", lambda: datetime.now(timezone.utc) + timedelta(hours=1))
    assert http.post(f"{MAILBOX}/messages", json={"session_id": handle}).status_code == 404


def test_mailbox_direct_requires_enabled_provider(http):
    target = {"provider_key": "unavailable", "email": "box@example.test"}
    assert http.post(f"{MAILBOX}/sessions", json=target).status_code == 503
    assert http.post(f"{MAILBOX}/messages", json=target).status_code == 503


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
