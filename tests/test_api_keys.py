import importlib
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient
from sqlalchemy import inspect
from sqlalchemy.exc import OperationalError
from sqlmodel import Session

import main
from api import provider_v1
from app.providers import api_keys, provider_api_logs
from db.api_call_logs_repository import ApiCallLogsRepository
from db.database import ApiCallLogModel, ProviderDefinitionModel, ProviderSessionModel, engine
from db.provider_sessions_repository import ProviderSessionsRepository
from db.provider_settings_repository import ProviderSettingsRepository


@pytest.fixture(autouse=True)
def isolated_keys(monkeypatch):
    monkeypatch.delenv("APP_PASSWORD", raising=False)
    monkeypatch.setattr(api_keys, "_last_touched", {})


@pytest.fixture
def http():
    return TestClient(main.app)


def create_key(http, **values):
    response = http.post("/api/api-keys", json={"name": "integration", "scopes": ["mailbox"], **values})
    assert response.status_code == 201, response.text
    key = response.json()
    assert response.headers["Cache-Control"] == "no-store"
    return key


def error_id(response, status, code):
    assert response.status_code == status, response.text
    payload = response.json()
    assert set(payload) == {"code", "message", "request_id"}
    assert payload["code"] == code
    assert payload["message"]
    assert re.fullmatch(r"req_[0-9a-f]{24}", payload["request_id"])
    assert response.headers["X-Request-Id"] == payload["request_id"]
    return payload["request_id"]


def test_schema_and_on_delete_set_null(http):
    schema = inspect(engine)
    expected_indexes = {
        "provider_sessions": {
            "ix_provider_sessions_key_status_created": ["api_key_id", "status", "created_at"],
            "ix_provider_sessions_status_expires": ["status", "expires_at"],
        },
        "api_call_logs": {
            "ix_api_call_logs_key_created": ["api_key_id", "created_at"],
            "ix_api_call_logs_type_created": ["provider_type", "created_at"],
        },
    }
    for table, indexes in expected_indexes.items():
        actual = {index["name"]: index["column_names"] for index in schema.get_indexes(table)}
        assert indexes.items() <= actual.items()
        assert all(fk["options"]["ondelete"] == "SET NULL" for fk in schema.get_foreign_keys(table))
    assert "updated_at" not in {column["name"] for column in schema.get_columns("provider_sessions")}
    assert "status" not in {column["name"] for column in schema.get_columns("api_call_logs")}
    for table, column in (("api_keys", "key"), ("api_call_logs", "request_id")):
        assert any(index["unique"] and index["column_names"] == [column] for index in schema.get_indexes(table))

    key = create_key(http)
    sessions = ProviderSessionsRepository()
    sessions.create(ProviderSessionModel(
        id="mbx_one", api_key_id=key["id"], provider_type="mailbox", provider_key="demo",
        external_id="upstream", resource_value="example@example.test",
        expires_at=datetime.now(timezone.utc) + timedelta(minutes=10),
    ))
    fields = dict(method="GET", path="/v1", status_code=200, latency_ms=5, api_key_id=key["id"], session_id="mbx_one")
    provider_api_logs.write_log(request_id="req_linked", **fields)
    assert http.delete(f"/api/api-keys/{key['id']}").json() == {"ok": True}
    assert sessions.get("mbx_one").api_key_id is None
    assert sessions.delete("mbx_one")
    provider_api_logs.write_log(request_id="req_in_flight", **fields)
    rows = provider_api_logs.list_logs()["items"]
    assert {row["request_id"] for row in rows} == {"req_linked", "req_in_flight"}
    assert all(row["api_key_id"] is row["session_id"] is row["api_key_name"] is None for row in rows)


def test_management_crud_filters_and_utc(http):
    active = create_key(http, name="  Mail%Desk  ", expires_in_days=2)
    assert re.fullmatch(r"sk-[A-Za-z0-9_-]{43}", active["api_key"])
    assert active["key_preview"] == f"{active['api_key'][:7]}...{active['api_key'][-4:]}"
    assert active["name"] == "Mail%Desk"
    assert datetime.fromisoformat(active["expires_at"]) > datetime.now(timezone.utc) + timedelta(days=1)
    disabled = create_key(http, scopes=["*"], enabled=False)
    expired = create_key(http, name="mailbox old", expires_at="2000-01-01T04:30:00+04:30")
    assert datetime.fromisoformat(expired["expires_at"]) == datetime(2000, 1, 1, tzinfo=timezone.utc)
    for params, expected in (
        ({"search": "MAIL%"}, active), ({"search": active["key_preview"]}, active),
        ({"status": "active"}, active), ({"status": "disabled"}, disabled),
        ({"status": "expired"}, expired), ({"scope": "*"}, disabled),
    ):
        result = http.get("/api/api-keys", params=params).json()
        assert result["total"] == 1
        assert result["items"][0]["api_key"] == expected["api_key"]
    assert http.get("/api/api-keys", params={"scope": "mail"}).json()["total"] == 0
    updated = http.patch(f"/api/api-keys/{expired['id']}", json={
        "name": "new", "scopes": ["sms"], "ip_whitelist": ["192.0.2.33/24"],
        "enabled": False, "expires_in_days": 10,
    }).json()
    assert updated["api_key"] == expired["api_key"]
    assert (updated["name"], updated["scopes"], updated["enabled"]) == ("new", ["sms"], False)
    assert updated["ip_whitelist"] == ["192.0.2.33/24"]
    assert datetime.fromisoformat(updated["expires_at"]) > datetime.now(timezone.utc) + timedelta(days=9)
    assert http.patch(f"/api/api-keys/{expired['id']}", json={"expires_at": None}).json()["expires_at"] is None
    assert http.patch("/api/api-keys/999", json={"name": "missing"}).status_code == 404
    assert http.delete("/api/api-keys/999").status_code == 404


@pytest.mark.parametrize("invalid", [
    {"name": " "}, {"scopes": []}, {"scopes": ["mailbox", "*", "bogus"]},
    {"scopes": "mailbox"}, {"ip_whitelist": ["invalid/24"]}, {"ip_whitelist": [123]},
    {"ip_whitelist": None}, {"expires_at": "sometimes"}, {"expires_in_days": 0},
    {"expires_in_days": True}, {"expires_in_days": 10**20},
    {"expires_in_days": 2, "expires_at": "2030-01-01T00:00:00Z"}, {"enabled": None},
])
def test_invalid_key_create_and_patch_return_400(http, invalid):
    key = create_key(http)
    assert http.post("/api/api-keys", json={"name": "base", "scopes": ["mailbox"], **invalid}).status_code == 400
    assert http.patch(f"/api/api-keys/{key['id']}", json=invalid).status_code == 400


def test_management_uses_existing_session_auth(http, monkeypatch):
    key = create_key(http)
    monkeypatch.setenv("APP_PASSWORD", "local-password")
    headers = {"Authorization": f"Bearer {key['api_key']}"}
    assert http.get("/api/api-keys", headers=headers).status_code == 401
    assert http.get("/v1/providers", headers=headers).status_code == 200
    assert http.post("/api/auth/session", json={"password": "local-password"}).status_code == 201
    assert http.get("/api/api-keys").json()["items"][0]["api_key"] == key["api_key"]
    error_id(http.get("/v1/providers"), 401, "API_KEY_REQUIRED")


@pytest.mark.parametrize(("values", "path", "status", "code"), [
    ({"enabled": False}, "/v1/providers", 401, "API_KEY_DISABLED"),
    ({"expires_at": "2000-01-01T00:00:00"}, "/v1/providers", 401, "API_KEY_EXPIRED"),
    ({"ip_whitelist": ["192.0.2.0/24"]}, "/v1/providers", 403, "IP_RESTRICTED"),
    ({}, "/v1/sms/activations", 403, "SCOPE_FORBIDDEN"),
])
def test_rejected_matched_keys_are_attributed(http, values, path, status, code):
    key = create_key(http, **values)
    request_id = error_id(http.get(path, headers={"X-API-Key": key["api_key"]}), status, code)
    rows = http.get("/api/provider-api/logs", params={"request_id": request_id}).json()["items"]
    assert [(row["api_key_id"], row["api_key_name"], row["status_code"], row["error"]) for row in rows] == [
        (key["id"], key["name"], status, code),
    ]
    assert http.get("/api/api-keys").json()["items"][0]["last_used_at"] is None


def test_ingress_guards_skip_lookup(http, monkeypatch):
    def unexpected_lookup(_):
        pytest.fail("gateway must reject before DB lookup")

    monkeypatch.setattr(api_keys._keys, "get_by_key", unexpected_lookup)
    request_ids = {
        error_id(http.get("/v1"), 401, "API_KEY_REQUIRED"),
        error_id(http.get("/v1/providers?key="), 400, "QUERY_API_KEY_FORBIDDEN"),
        error_id(http.get("/v1/providers?%61pi_key=sk-secret"), 400, "QUERY_API_KEY_FORBIDDEN"),
        error_id(http.get("/v1/providers", headers={"X-API-Key": "a" * 129}), 401, "INVALID_API_KEY"),
        error_id(http.get("/v1/providers", headers={"Authorization": "bEaReR " + "a" * 129}), 401, "INVALID_API_KEY"),
        error_id(http.post("/v1", headers={"Content-Length": str(provider_v1.MAX_BODY_BYTES + 1)}),
                 413, "REQUEST_BODY_TOO_LARGE"),
        error_id(http.post("/v1", headers={"Content-Length": "1"},
                           content=b"x" * (provider_v1.MAX_BODY_BYTES + 1)), 413, "REQUEST_BODY_TOO_LARGE"),
    }
    rows = http.get("/api/provider-api/logs").json()["items"]
    assert len(request_ids) == len(rows) == 7
    assert request_ids == {row["request_id"] for row in rows}
    assert all(row["api_key_id"] is None for row in rows)
    assert "sk-secret" not in str(rows)


def test_unknown_key_and_throttled_touch(http, monkeypatch):
    key = create_key(http)
    error_id(http.get("/v1/providers", headers={"X-API-Key": "sk-unknown"}), 401, "INVALID_API_KEY")
    clock = iter([100, 129.9, 130, 160])
    monkeypatch.setattr(api_keys, "monotonic", lambda: next(clock))
    touches = []
    original_touch = api_keys._keys.touch

    def track_touch(key_id, at):
        touches.append(key_id)
        if len(touches) == 3:
            raise OperationalError("UPDATE", {}, Exception("locked"))
        original_touch(key_id, at)

    monkeypatch.setattr(api_keys._keys, "touch", track_touch)
    for _ in range(4):
        assert http.get("/v1/providers", headers={"X-API-Key": key["api_key"]}).status_code == 200
    assert touches == [key["id"]] * 3
    row = http.get("/api/api-keys").json()["items"][0]
    assert row["today_calls"] == row["total_calls"] == 4
    assert datetime.fromisoformat(row["last_used_at"]).tzinfo is not None


def test_discovery_only_returns_public_metadata(http):
    settings = ProviderSettingsRepository()
    for domain, provider_key, enabled in (("mailbox", "m1", True), ("mailbox", "m2", False), ("sms", "s1", True)):
        with Session(engine, expire_on_commit=False) as session:
            definition = ProviderDefinitionModel(provider_type=domain, provider_key=provider_key, description="Public")
            session.add(definition)
            session.commit()
        settings.save(definition_id=definition.id, display_name="Demo", enabled=enabled,
                      is_default=enabled, config={"private_url": "private"}, auth={"password": "secret"})
    key = create_key(http, ip_whitelist=["2001:db8::1/64"])
    headers = {"Authorization": f"bEaReR {key['api_key']}", "X-Forwarded-For": "2001:db8::9, 192.0.2.1"}
    reply = http.get("/v1/providers", headers=headers)
    assert reply.json() == {"items": [{
        "provider_type": "mailbox", "provider_key": "m1", "label": "Demo",
        "description": "Public", "is_default": True,
    }]}
    assert http.get("/v1/providers?provider_type=sms", headers=headers).json() == {"items": []}
    assert http.get("/v1/providers", headers={"X-API-Key": key["api_key"]}).status_code == 403
    wildcard = create_key(http, scopes=["*"])
    headers = {"X-API-Key": wildcard["api_key"]}
    items = http.get("/v1/providers?provider_type=sms", headers=headers).json()["items"]
    assert [item["provider_key"] for item in items] == ["s1"]
    transport_ip_key = create_key(http, ip_whitelist=["192.0.2.8"])
    peer = TestClient(main.app, client=("192.0.2.8", 50000))
    assert peer.get("/v1/providers", headers={"X-API-Key": transport_ip_key["api_key"]}).status_code == 200


def test_gateway_replays_body_and_maps_wave2_errors(monkeypatch):
    with monkeypatch.context() as routes:
        router = provider_v1.router
        routes.setattr(router, "routes", list(router.routes))

        @router.post("/mailbox/test")
        def fake_provider(request: Request):
            body = request.state.request_summary
            if body.get("timeout"):
                raise provider_v1.V1ApiError(504, "PROVIDER_TIMEOUT", "Timed out")
            if body.get("crash"):
                raise RuntimeError("Private failure")
            return {"ok": True}

        app = FastAPI()
        app.add_middleware(provider_v1.V1GatewayMiddleware)
        app.add_exception_handler(provider_v1.V1ApiError, provider_v1.handle_v1_error)
        def handle_internal_error(request, error):
            return provider_v1.v1_error_response(
                request, provider_v1.V1ApiError(500, "INTERNAL_ERROR", "Internal server error"),
            )

        app.add_exception_handler(Exception, handle_internal_error)
        app.include_router(router, prefix="/v1")
    
        http = TestClient(app)
        key = api_keys.create_key(name="gateway", scopes=["*"])
        headers = {"X-API-Key": key["api_key"]}
        monkeypatch.setattr(provider_v1, "MAX_BODY_BYTES", len(b'{"image_b64":"secret"}'))
        response = http.post("/v1/mailbox/test", headers=headers, content=iter([b'{"image_b64":', b'"secret"}']))
        assert response.json() == {"ok": True}
        error_id(http.post("/v1/mailbox/test", headers=headers, content=iter([b"0" * 15, b"1" * 8])),
                 413, "REQUEST_BODY_TOO_LARGE")
        error_id(http.post("/v1/mailbox/test", headers=headers, json={"timeout": True}), 504, "PROVIDER_TIMEOUT")
        error_id(http.post("/v1/mailbox/test", headers=headers, json={"crash": True}), 500, "INTERNAL_ERROR")
        error_id(http.post("/v1/mailbox/test", headers=headers, content=b"{"), 400, "BAD_REQUEST")
        row = provider_api_logs.list_logs(request_id=response.headers["X-Request-Id"])["items"][0]
        assert row["request_summary"] == {}
        assert row["provider_type"] == "mailbox"


@pytest.mark.parametrize("with_static", [False, True])
def test_unknown_paths_return_json_with_or_without_spa(tmp_path, monkeypatch, with_static):
    with monkeypatch.context() as config:
        if with_static:
            static_dir = tmp_path / "static"
            (static_dir / "assets").mkdir(parents=True)
            (static_dir / "index.html").write_text("<html>SPA</html>", encoding="utf-8")
        original_dirname = main.os.path.dirname
        main_path = Path(main.__file__)
        config.setattr(main.os.path, "dirname", lambda path: str(tmp_path) if path == str(main_path) else original_dirname(path))
        app = importlib.reload(main).app
    try:
        http = TestClient(app)
        key = create_key(http)
        headers = {"X-API-Key": key["api_key"]}
        for path in ("/v1", "/v1/", "/v1/nonexistent"):
            error_id(http.get(path, headers=headers), 404, "NOT_FOUND")
            error_id(http.post(path, headers=headers), 404, "NOT_FOUND")
        error_id(http.post("/v1/providers", headers=headers), 405, "METHOD_NOT_ALLOWED")
        other = http.get("/v10")
        assert "X-Request-Id" not in other.headers
        assert other.status_code == (200 if with_static else 404)
        if with_static:
            assert other.text == "<html>SPA</html>"
    finally:
        importlib.reload(main)


def test_log_filters_stats_redaction_and_cleanup(http):
    key = create_key(http)
    now = datetime.now(timezone.utc)
    sessions = ProviderSessionsRepository()

    def save_session(session_id, expires_at):
        item = ProviderSessionModel(
            id=session_id, api_key_id=key["id"], provider_type="mailbox", provider_key="demo",
            external_id="upstream", resource_value="example@example.test", expires_at=expires_at,
        )
        item.set_context({"private": "server-only"})
        sessions.create(item)

    save_session("mbx_one", now + timedelta(minutes=5))
    save_session("mbx_stale", now - timedelta(minutes=5))
    save_session("mbx_closed", now + timedelta(minutes=5))
    closed = sessions.update("mbx_closed", status="completed", closed_at=now, result={"code": "000000"})
    assert closed.get_result() == {"code": "000000"}
    assert sessions.get("mbx_closed").get_context() == {"private": "server-only"}
    token = key["api_key"]
    provider_api_logs.write_log(
        request_id="req_recent", api_key_id=key["id"], session_id="mbx_one", method="POST",
        path=f"/v1/mailbox/{token}", status_code=201, latency_ms=20, provider_type="mailbox",
        error=f"stray {token}", request_summary={"image_b64": "raw", "query": [
            {"Images": ["raw"], "API_KEY": "plain", "Context_JSON": "server-only", "safe": token},
        ]}, response_summary={"Authorization": "private", "count": 1},
    )
    ApiCallLogsRepository().create(ApiCallLogModel(
        request_id="req_old", api_key_id=key["id"], method="POST", path="/v1/sms",
        status_code=503, latency_ms=10, provider_type="sms", created_at=now - timedelta(days=35),
    ))
    filtered = http.get("/api/provider-api/logs", params={
        "api_key_id": key["id"], "provider_type": "mailbox", "status_group": "2xx", "status_code": 201,
        "request_id": "req_recent", "session_id": "mbx_one", "days": 1,
    }).json()
    row, = filtered["items"]
    assert row["api_key_name"] == key["name"]
    assert row["request_summary"] == {"query": [{"safe": "[REDACTED]"}]}
    assert row["response_summary"] == {"count": 1}
    assert row["error"] == "stray [REDACTED]"
    assert token not in str(row)
    paged = http.get("/api/provider-api/logs?page=2&page_size=1").json()
    assert (paged["page"], paged["page_size"], paged["total"]) == (2, 1, 2)
    assert paged["items"][0]["request_id"] == "req_old"
    assert http.get("/api/provider-api/logs?status_group=5xx").json()["total"] == 1
    assert http.get("/api/provider-api/logs?status_group=4xx").json()["total"] == 0
    query = dict(api_key_id=key["id"])
    assert http.get("/api/provider-api/stats", params=query).json() == {
        "total_calls": 2, "success_calls": 1, "success_rate": 50.0, "avg_latency_ms": 15, "active_sessions": 1,
    }
    assert http.get("/api/provider-api/stats", params={**query, "days": 1}).json()["total_calls"] == 1
    assert http.get("/api/provider-api/stats?api_key_id=999").json()["active_sessions"] == 0
    key_row = http.get("/api/api-keys").json()["items"][0]
    assert (key_row["today_calls"], key_row["total_calls"]) == (1, 2)
    listed = http.get("/api/provider-api/sessions", params={
        **query, "status": "completed", "provider_type": "mailbox", "page_size": 1,
    }).json()
    assert listed["total"] == 1
    session_row, = listed["items"]
    assert session_row["api_key_name"] == key["name"]
    assert session_row["result"] == {"code": "000000"}
    assert "context_json" not in session_row
    for days in ("-1", "invalid", str(10**20)):
        assert http.delete("/api/provider-api/logs", params={"before_days": days}).status_code == 400
    assert http.delete("/api/provider-api/logs?before_days=30").json() == {"ok": True, "deleted": 1}
    assert http.get("/api/provider-api/logs").json()["total"] == 1
