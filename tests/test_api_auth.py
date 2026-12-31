"""Session authentication and HttpOnly cookie security tests."""
from __future__ import annotations

import pytest

import api.task_commands as task_commands_api


def test_public_endpoints_without_session(client, monkeypatch):
    monkeypatch.setenv("APP_PASSWORD", "secret")
    assert client.get("/api/health").status_code == 200
    assert client.get("/api/ready").status_code == 200
    check = client.get("/api/auth/session")
    assert check.status_code == 200
    assert check.json() == {"required": True, "authenticated": False}
    assert client.delete("/api/auth/session").status_code == 200
    login = client.post("/api/auth/session")
    assert login.status_code == 401
    assert login.json()["ok"] is False
    assert login.json()["error"]
    assert client.post("/api/auth/session", json={"password": "secret"}).status_code == 201


def test_non_ascii_password_and_invalid_signature(client, monkeypatch):
    monkeypatch.setenv("APP_PASSWORD", "中文密码")
    headers = {"Authorization": "Bearer v1.nonce.错误".encode("utf-8")}
    assert client.get("/api/stats/overview", headers=headers).status_code == 401
    assert client.post("/api/auth/session", json={"password": "错误密码"}).status_code == 401
    assert client.post("/api/auth/session", json={"password": "中文密码"}).status_code == 201
    assert client.get("/api/stats/overview").status_code == 200


def test_login_issues_opaque_derived_token_and_httponly_cookie(client, monkeypatch):
    monkeypatch.setenv("APP_PASSWORD", "super-secret-pass!")

    first = client.post("/api/auth/session", json={"password": "super-secret-pass!"})
    assert first.status_code == 201
    body = first.json()
    token1 = body["token"]
    assert body["ok"] is True
    assert token1.startswith("v1.")
    assert token1 != "super-secret-pass!"
    assert "super-secret-pass!" not in token1

    set_cookie = first.headers.get("set-cookie", "")
    assert f"_auth={token1}" in set_cookie
    assert "HttpOnly" in set_cookie
    assert "samesite=lax" in set_cookie.lower()
    assert "Path=/api" in set_cookie
    assert "Secure" not in set_cookie

    # Each login issues a distinct opaque token.
    second = client.post("/api/auth/session", json={"password": "super-secret-pass!"})
    assert second.status_code == 201
    assert second.json()["token"] != token1


@pytest.mark.parametrize("origin, headers", [
    ("https://testserver", {}),
    ("http://testserver", {"X-Forwarded-Proto": "https"}),
])
def test_https_login_and_logout_set_secure_cookie(client, monkeypatch, origin, headers):
    monkeypatch.setenv("APP_PASSWORD", "secret")
    login = client.post(f"{origin}/api/auth/session", json={"password": "secret"}, headers=headers)
    assert login.status_code == 201
    assert "Secure" in login.headers["set-cookie"]
    logout = client.delete(f"{origin}/api/auth/session", headers=headers)
    assert logout.status_code == 200
    assert "Secure" in logout.headers["set-cookie"]


def test_invalid_login_returns_401_without_cookie(client, monkeypatch):
    monkeypatch.setenv("APP_PASSWORD", "secret")
    for payload in [{"password": "wrong"}, {"password": ""}, {}]:
        resp = client.post("/api/auth/session", json=payload)
        assert resp.status_code == 401
        assert resp.json()["ok"] is False
        assert "set-cookie" not in resp.headers


def test_plaintext_password_rejected_and_case_insensitive_bearer_accepted(client, monkeypatch):
    monkeypatch.setenv("APP_PASSWORD", "secret-123")
    protected = "/api/stats/overview"

    # Raw password must never be accepted in Authorization or _auth cookie.
    assert client.get(protected, headers={"Authorization": "Bearer secret-123"}).status_code == 401
    client.cookies.set("_auth", "secret-123")
    assert client.get(protected).status_code == 401
    assert client.get("/api/auth/session").json() == {"required": True, "authenticated": False}
    client.cookies.clear()

    login = client.post("/api/auth/session", json={"password": "secret-123"})
    token = login.json()["token"]
    client.cookies.clear()

    assert client.get(protected, headers={"Authorization": f"bearer {token}"}).status_code == 200
    assert client.get(protected, headers={"Authorization": f"BEARER   {token}"}).status_code == 200
    assert client.get(
        "/api/auth/session",
        headers={"Authorization": f"bearer {token}"},
    ).json() == {"required": True, "authenticated": True}


def test_rotating_app_password_invalidates_existing_sessions(client, monkeypatch):
    monkeypatch.setenv("APP_PASSWORD", "password-v1")
    login = client.post("/api/auth/session", json={"password": "password-v1"})
    token = login.json()["token"]
    assert client.get("/api/stats/overview").status_code == 200

    monkeypatch.setenv("APP_PASSWORD", "password-v2")
    assert client.get("/api/stats/overview").status_code == 401
    assert client.get("/api/stats/overview", headers={"Authorization": f"Bearer {token}"}).status_code == 401
    assert client.get("/api/auth/session").json() == {"required": True, "authenticated": False}


def test_logout_clears_cookie_and_revokes_browser_access(client, monkeypatch):
    monkeypatch.setenv("APP_PASSWORD", "secret")
    assert client.post("/api/auth/session", json={"password": "secret"}).status_code == 201
    assert client.get("/api/stats/overview").status_code == 200

    logout = client.delete("/api/auth/session")
    assert logout.status_code == 200
    assert logout.json() == {"ok": True}
    set_cookie = logout.headers.get("set-cookie", "")
    assert "_auth=" in set_cookie
    assert "Path=/api" in set_cookie
    assert "Max-Age=0" in set_cookie
    assert "Secure" not in set_cookie

    assert client.get("/api/stats/overview").status_code == 401
    assert client.get("/api/auth/session").json() == {"required": True, "authenticated": False}


def test_sse_log_stream_authenticates_via_login_cookie(client, monkeypatch):
    monkeypatch.setenv("APP_PASSWORD", "secret")
    monkeypatch.setattr(task_commands_api.query_service, "get_task", lambda task_id: {"id": task_id})

    async def fake_stream(task_id: str, since: int = 0):
        yield 'data: {"id": 1, "message": "hello"}\n\n'

    monkeypatch.setattr(task_commands_api.command_service, "stream_task_events", fake_stream)

    # Unauthenticated EventSource request is blocked with 401.
    assert client.get("/api/tasks/task-1/events/stream").status_code == 401

    # After login, browser cookie alone authenticates the SSE stream without Authorization header.
    assert client.post("/api/auth/session", json={"password": "secret"}).status_code == 201
    stream_resp = client.get("/api/tasks/task-1/events/stream")
    assert stream_resp.status_code == 200
    assert stream_resp.headers["content-type"].startswith("text/event-stream")
    assert '"message": "hello"' in stream_resp.text
