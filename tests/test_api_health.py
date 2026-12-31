"""Health / readiness endpoint tests."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient


@pytest.mark.parametrize("fail_start", [False, True])
def test_lifespan_startup_and_shutdown_order(monkeypatch, fail_start):
    import main

    calls = []
    for name in ("init_db", "seed_provider_definitions", "startup_all", "shutdown_all"):
        monkeypatch.setattr(main, name, lambda *args, name=name, **kwargs: calls.append(name))
    monkeypatch.setattr(main.task_runtime, "start", lambda: calls.append("task_runtime.start"))
    monkeypatch.setattr(main.task_runtime, "stop", lambda: calls.append("task_runtime.stop"))
    monkeypatch.setattr(main.lifecycle_worker, "stop", lambda: calls.append("lifecycle_worker.stop"))

    def start_lifecycle():
        calls.append("lifecycle_worker.start")
        if fail_start:
            raise RuntimeError("lifecycle startup failed")

    monkeypatch.setattr(main.lifecycle_worker, "start", start_lifecycle)
    startup = [
        "init_db",
        "seed_provider_definitions",
        "startup_all",
        "task_runtime.start",
        "lifecycle_worker.start",
    ]
    shutdown = ["lifecycle_worker.stop", "task_runtime.stop", "shutdown_all"]
    if fail_start:
        with pytest.raises(RuntimeError, match="lifecycle startup failed"), TestClient(main.app):
            pytest.fail("lifespan yielded after a worker failed to start")
    else:
        with TestClient(main.app):
            assert calls == startup
    assert calls == startup + shutdown


def test_health(client):
    resp = client.get("/api/health")
    assert resp.status_code == 200
    data = resp.json()
    assert data.get("ok") is True


def test_ready(client):
    resp = client.get("/api/ready")
    assert resp.status_code == 200


def test_auth_without_password(client, monkeypatch):
    monkeypatch.delenv("APP_PASSWORD", raising=False)
    assert client.get("/api/stats/overview").status_code == 200
    assert client.get("/api/auth/session").json() == {"required": False, "authenticated": True}
    assert client.post("/api/auth/session", json={}).json() == {"ok": True}
    monkeypatch.setenv("APP_PASSWORD", "   ")
    assert client.post("/api/auth/session").json() == {"ok": True}


def test_auth_with_password(client, monkeypatch):
    monkeypatch.setenv("APP_PASSWORD", "  test-password  ")
    path = "/api/stats/overview"
    assert client.get(path).status_code == 401
    assert client.get(path, headers={"Authorization": "Bearer wrong"}).status_code == 401
    assert client.get(path, headers={"Authorization": "Bearer test-password"}).status_code == 401

    login = client.post("/api/auth/session", json={"password": "test-password"})
    assert login.status_code == 201
    token = login.json()["token"]
    assert login.json()["ok"] is True
    assert token and token != "test-password"
    assert "test-password" not in token
    assert client.get("/api/auth/session").json() == {"required": True, "authenticated": True}
    assert client.get(path).status_code == 200

    client.cookies.clear()
    assert client.get(path, headers={"Authorization": f"Bearer {token}"}).status_code == 200
