"""Platform listing endpoint tests."""
from __future__ import annotations

from sqlmodel import Session

from core.schemas import TASK_TYPE_PLATFORM_ACTION
from db.database import TaskModel, engine
from platforms import get


def test_list_platforms(client):
    resp = client.get("/api/platforms")
    assert resp.status_code == 200
    data = resp.json()
    assert isinstance(data, list)
    names = [p["name"] for p in data]
    # At least the core platforms should be loaded
    assert "chatgpt" in names
    assert "cursor" in names


def test_platform_has_required_fields(client):
    resp = client.get("/api/platforms")
    data = resp.json()
    for platform in data:
        assert "name" in platform
        assert "display_name" in platform
        assert "version" in platform
        assert "supported_executors" in platform
        assert isinstance(platform["supported_executors"], list)
        plugin = get(platform["name"])
        assert platform["allowed_plans"] == list(plugin.allowed_plans)
        assert platform["supported_executors"] == list(plugin.supported_executors)
        assert platform["supported_identity_modes"] == list(plugin.supported_identity_modes)
        assert platform["supported_oauth_providers"] == list(plugin.supported_oauth_providers)


def test_platform_plan_normalizer_rejects_undeclared_values():
    from platforms import normalize_platform_plan

    assert normalize_platform_plan("grok", "unknown") == "unknown"
    assert normalize_platform_plan("grok", "super-grok") == "unknown"


def test_platform_actions_and_capabilities(client):
    plugin = get("chatgpt")
    actions = client.get("/api/platforms/chatgpt/actions")
    capabilities = client.get("/api/platforms/chatgpt/capabilities")

    assert actions.status_code == 200
    assert [action["id"] for action in actions.json()["actions"]] == [
        action["id"] for action in plugin.get_platform_actions()
    ]
    assert capabilities.status_code == 200
    assert capabilities.json() == plugin.get_platform_capabilities()
    for resource in ("actions", "capabilities"):
        assert client.get(f"/api/platforms/unknown-platform/{resource}").status_code == 404


def test_account_action_queues_task_for_accounts_platform(client):
    account = client.post("/api/accounts", json={
        "platform": "chatgpt", "email": "action@example.com", "password": "secret",
    }).json()
    action_id = get("chatgpt").get_platform_actions()[0]["id"]
    params = {"example": "value"}

    response = client.post(f"/api/accounts/{account['id']}/actions/{action_id}", json={"params": params})

    assert response.status_code == 202
    task = response.json()
    assert task["platform"] == "chatgpt"
    assert task["type"] == TASK_TYPE_PLATFORM_ACTION
    with Session(engine) as session:
        stored = session.get(TaskModel, task["task_id"])
        assert stored.platform == "chatgpt"
        assert stored.get_payload() == {
            "account_id": account["id"], "action_id": action_id, "params": params,
        }
    assert client.post(f"/api/accounts/99999/actions/{action_id}", json={}).status_code == 404


def test_legacy_action_routes_removed():
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from api.actions import router

    app = FastAPI()
    app.include_router(router, prefix="/api")
    with TestClient(app) as client:
        assert client.get("/api/actions/chatgpt").status_code in {404, 405}
        assert client.get("/api/actions/chatgpt/capabilities").status_code in {404, 405}
        assert client.post("/api/actions/chatgpt/1/check", json={}).status_code in {404, 405}


def test_account_platform_openapi_contract(client):
    paths = client.get("/api/openapi.json").json()["paths"]
    expected = {
        "/api/accounts": {"get": "200", "post": "201", "delete": "200"},
        "/api/accounts/stats": {"get": "200"},
        "/api/accounts/exports": {"get": "200", "post": "200"},
        "/api/accounts/imports": {"post": "200"},
        "/api/accounts/checks": {"post": "202"},
        "/api/accounts/{account_id}": {"get": "200", "patch": "200", "delete": "200"},
        "/api/accounts/{account_id}/actions/{action_id}": {"post": "202"},
        "/api/platforms": {"get": "200"},
        "/api/platforms/{platform}/actions": {"get": "200"},
        "/api/platforms/{platform}/capabilities": {"get": "200"},
        "/api/platforms/grok/oauth-tasks": {"post": "202"},
    }
    prefixes = ("/api/accounts", "/api/platforms", "/api/actions", "/api/oauth")
    assert {path for path in paths if any(path == p or path.startswith(p + "/") for p in prefixes)} == expected.keys()
    for path, methods in expected.items():
        assert paths[path].keys() == methods.keys()
        for method, status in methods.items():
            operation = paths[path][method]
            assert operation["summary"] and operation["tags"]
            content = operation["responses"][status]["content"]
            if path == "/api/accounts/exports":
                assert "Content-Disposition" in operation["responses"][status]["headers"]
                media_types = {"text/csv"} if method == "get" else {
                    "text/csv", "text/plain", "application/json", "application/zip",
                }
                assert content.keys() == media_types
                assert all(media["schema"] == {"type": "string", "format": "binary"} for media in content.values())
            else:
                schema = content["application/json"]["schema"]
                assert "$ref" in schema or schema.get("type") == "array"
