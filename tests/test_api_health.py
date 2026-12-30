"""Health / readiness endpoint tests."""
from __future__ import annotations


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
    assert client.get("/api/auth/check").json() == {"required": False}
    assert client.post("/api/auth/login", json={}).json() == {"ok": True}


def test_auth_with_password(client, monkeypatch):
    monkeypatch.setenv("APP_PASSWORD", "  test-password  ")
    path = "/api/stats/overview"
    assert client.get(path).status_code == 401
    assert client.get(path, headers={"Authorization": "Bearer wrong"}).status_code == 401
    assert client.get("/api/health").status_code == 200
    assert client.get("/api/ready").status_code == 200
    assert client.get("/api/auth/check").json() == {"required": True}
    assert client.post("/api/auth/login", json={"password": "wrong"}).json()["ok"] is False
    login = client.post("/api/auth/login", json={"password": "test-password"})
    assert login.json() == {"ok": True, "token": "test-password"}
    assert client.get(path, headers={"Authorization": f"Bearer {login.json()['token']}"}).status_code == 200
    client.cookies.set("_auth", "test-password")
    assert client.get(path).status_code == 200
