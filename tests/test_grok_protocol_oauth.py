from __future__ import annotations

import base64
import json
import sys
import types
import threading
import time
from datetime import datetime, timezone

import pytest


class _SessionPlaceholder:
    def __init__(self, *args, **kwargs):
        raise AssertionError("production curl session must not be created in this test")


if "curl_cffi" not in sys.modules:
    curl_cffi = types.ModuleType("curl_cffi")
    curl_cffi.requests = types.SimpleNamespace(Session=_SessionPlaceholder)
    sys.modules["curl_cffi"] = curl_cffi

from platforms.grok import protocol_mailbox
from platforms.grok.errors import CredentialRejected, TemporaryUpstreamError
from platforms.grok.protocol_mailbox import GrokProtocolMailboxWorker, GrokProtocolOauthWorker


class FakeCookie:
    def __init__(self, name: str, value: str):
        self.name = name
        self.value = value


class FakeCookies:
    def __init__(self, values=()):
        self.values = [FakeCookie(name, value) for name, value in values]

    def __iter__(self):
        return iter(self.keys())

    def keys(self):
        return [cookie.name for cookie in self.values]

    def items(self):
        return [(cookie.name, cookie.value) for cookie in self.values]

    def set(self, name, value, **kwargs):
        self.values = [cookie for cookie in self.values if cookie.name != name]
        self.values.append(FakeCookie(name, value))


class FakeResponse:
    def __init__(self, status_code: int, *, url: str = "", text: str = "", json_data=None):
        self.status_code = status_code
        self.url = url
        self.text = text
        self._json_data = json_data

    def json(self):
        if isinstance(self._json_data, BaseException):
            raise self._json_data
        return self._json_data


class FakeSession:
    def __init__(self, cookies=(), responses=()):
        self.cookies = FakeCookies(cookies)
        self.proxies = {}
        self.headers = {}
        self.calls = []
        self.responses = list(responses)

    def _request(self, method, url, **kwargs):
        self.calls.append((method, url, kwargs))
        response = self.responses.pop(0)
        if isinstance(response, BaseException):
            raise response
        return response

    def get(self, url, **kwargs):
        return self._request("GET", url, **kwargs)

    def post(self, url, **kwargs):
        return self._request("POST", url, **kwargs)


class FakeMailboxClient:
    def __init__(self, cookies=()):
        self.s = types.SimpleNamespace(cookies=FakeCookies(cookies))

    def step1_send_otp(self, email):
        pass

    def step2_verify_otp(self, email, code):
        pass

    def step3_signup(self, email, password, code, given_name, family_name):
        return {}

    def step4_set_cookies(self, signup_body):
        pass


def jwt_with_payload(payload: dict) -> str:
    def encode(value: dict) -> str:
        raw = json.dumps(value, separators=(",", ":")).encode()
        return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()

    return f"{encode({'alg': 'none'})}.{encode(payload)}.signature"


def test_run_with_session_requires_both_sso_cookies():
    worker = GrokProtocolOauthWorker(log_fn=lambda message: None)
    session = FakeSession((("sso", "read-token"),))

    with pytest.raises(RuntimeError, match="sso-rw"):
        worker.run_with_session(session)

    assert session.calls == []


def test_run_with_cookies_injects_both_cookies(monkeypatch):
    worker = GrokProtocolOauthWorker(log_fn=lambda message: None)
    session = FakeSession()
    monkeypatch.setattr(worker, "_new_session", lambda: session)
    monkeypatch.setattr(worker, "_authorize", lambda current: {"session": current})

    result = worker.run_with_cookies(sso="read-token", sso_rw="write-token")

    assert result == {"session": session}
    assert dict(session.cookies.items()) == {
        "sso": "read-token",
        "sso-rw": "write-token",
    }


def test_refresh_with_token_uses_refresh_grant_and_allows_omitted_refresh_token(monkeypatch):
    now = datetime(2026, 7, 13, 6, 0, tzinfo=timezone.utc)
    session = FakeSession(
        responses=[
            FakeResponse(
                200,
                json_data={
                    "access_token": jwt_with_payload({"exp": now.timestamp() + 3600}),
                    "expires_in": 3600,
                    "token_type": "Bearer",
                },
            )
        ]
    )
    worker = GrokProtocolOauthWorker(log_fn=lambda message: None)
    monkeypatch.setattr(worker, "_new_session", lambda: session)
    monkeypatch.setattr(protocol_mailbox, "_utc_now", lambda: now)

    result = worker.refresh_with_token("old-refresh-token")

    assert session.calls[0][0] == "POST"
    assert session.calls[0][1] == protocol_mailbox.GROK_OAUTH_TOKEN_URL
    assert session.calls[0][2]["data"] == {
        "grant_type": "refresh_token",
        "refresh_token": "old-refresh-token",
        "client_id": protocol_mailbox.GROK_OAUTH_CLIENT_ID,
    }
    assert result["refresh_token"] == ""
    assert result["expired"] == "2026-07-13T07:00:00Z"


@pytest.mark.parametrize("status_code", [400, 401])
def test_refresh_with_token_classifies_rejected_credentials(status_code, monkeypatch):
    session = FakeSession(
        responses=[FakeResponse(status_code, text="secret upstream response")]
    )
    worker = GrokProtocolOauthWorker(log_fn=lambda message: None)
    monkeypatch.setattr(worker, "_new_session", lambda: session)

    with pytest.raises(CredentialRejected) as caught:
        worker.refresh_with_token("secret-refresh-token")

    assert "secret" not in str(caught.value)


@pytest.mark.parametrize("status_code", [403, 429, 500])
def test_refresh_with_token_classifies_other_http_failures_as_temporary(
    status_code,
    monkeypatch,
):
    session = FakeSession(
        responses=[FakeResponse(status_code, text="secret upstream response")]
    )
    worker = GrokProtocolOauthWorker(log_fn=lambda message: None)
    monkeypatch.setattr(worker, "_new_session", lambda: session)

    with pytest.raises(TemporaryUpstreamError) as caught:
        worker.refresh_with_token("secret-refresh-token")

    assert "secret" not in str(caught.value)


@pytest.mark.parametrize(
    "network_error",
    [TimeoutError("secret timeout detail"), ConnectionError("secret connection detail")],
)
def test_refresh_with_token_classifies_network_failures_as_temporary(
    network_error,
    monkeypatch,
):
    session = FakeSession(responses=[network_error])
    worker = GrokProtocolOauthWorker(log_fn=lambda message: None)
    monkeypatch.setattr(worker, "_new_session", lambda: session)

    with pytest.raises(TemporaryUpstreamError) as caught:
        worker.refresh_with_token("secret-refresh-token")

    assert "secret" not in str(caught.value)


@pytest.mark.parametrize("payload", [{}, {"access_token": " "}])
def test_refresh_with_token_rejects_success_response_without_access_token(
    payload,
    monkeypatch,
):
    session = FakeSession(responses=[FakeResponse(200, json_data=payload)])
    worker = GrokProtocolOauthWorker(log_fn=lambda message: None)
    monkeypatch.setattr(worker, "_new_session", lambda: session)

    with pytest.raises(CredentialRejected):
        worker.refresh_with_token("refresh-token")


@pytest.mark.parametrize(
    "payload",
    [ValueError("secret invalid json"), []],
)
def test_refresh_with_token_classifies_invalid_payload_as_temporary(payload, monkeypatch):
    session = FakeSession(responses=[FakeResponse(200, json_data=payload)])
    worker = GrokProtocolOauthWorker(log_fn=lambda message: None)
    monkeypatch.setattr(worker, "_new_session", lambda: session)

    with pytest.raises(TemporaryUpstreamError) as caught:
        worker.refresh_with_token("secret-refresh-token")

    assert "secret" not in str(caught.value)


def test_run_with_session_completes_oauth_and_returns_metadata(monkeypatch):
    now = datetime(2026, 7, 13, 6, 0, tzinfo=timezone.utc)
    access_token = jwt_with_payload({"exp": now.timestamp() + 3600})
    session = FakeSession(
        (("sso", "read-token"), ("sso-rw", "write-token")),
        responses=[
            FakeResponse(
                200,
                url="https://auth.x.ai/oauth2/consent?request=1",
                text="consent",
            ),
            FakeResponse(
                200,
                text='1:{"success":true,"action":"allow","code":"auth-code"}',
            ),
            FakeResponse(
                200,
                json_data={
                    "access_token": access_token,
                    "refresh_token": "refresh-token",
                    "id_token": "id-token",
                    "token_type": "Bearer",
                    "expires_in": 7200,
                },
            ),
        ],
    )
    worker = GrokProtocolOauthWorker(log_fn=lambda message: None)
    monkeypatch.setattr(protocol_mailbox, "_utc_now", lambda: now, raising=False)
    monkeypatch.setattr(
        protocol_mailbox, "_cached_consent_action_id", lambda: "cached-action-id"
    )

    result = worker.run_with_session(session)

    assert [call[0] for call in session.calls] == ["GET", "POST", "POST"]
    assert session.calls[0][1] == "https://auth.x.ai/oauth2/authorize"
    assert session.calls[1][2]["headers"]["Next-Action"] == "cached-action-id"
    consent_payload = json.loads(session.calls[1][2]["data"])
    assert consent_payload[0]["action"] == "allow"
    assert session.calls[2][2]["data"]["code"] == "auth-code"
    assert result == {
        "auth_kind": "oauth",
        "access_token": access_token,
        "refresh_token": "refresh-token",
        "id_token": "id-token",
        "token_type": "Bearer",
        "expires_in": 7200,
        "expired": "2026-07-13T07:00:00Z",
        "last_refresh": "2026-07-13T06:00:00Z",
    }


def test_consent_reresolves_action_id_on_stale_next_action(monkeypatch):
    now = datetime(2026, 7, 13, 6, 0, tzinfo=timezone.utc)
    access_token = jwt_with_payload({"exp": now.timestamp() + 3600})
    fresh_action_id = "a" * 42
    chunk_js = (
        'createServerReference("%s",callServer,void 0,'
        'findSourceMapURL,"submitOAuth2Consent")' % fresh_action_id
    )
    consent_html = '<script src="/_next/static/chunks/consent.js"></script>'
    session = FakeSession(
        (("sso", "read-token"), ("sso-rw", "write-token")),
        responses=[
            # authorize -> consent 页
            FakeResponse(
                200,
                url="https://auth.x.ai/oauth2/consent?request=1",
                text=consent_html,
            ),
            # 首次 consent POST：缓存 action ID 已失效
            FakeResponse(404, text="Server action not found."),
            # 拉取 chunk（含新 action ID）
            FakeResponse(200, text=chunk_js),
            # 重试 consent POST：成功
            FakeResponse(200, text='1:{"success":true,"code":"auth-code"}'),
            # token 交换
            FakeResponse(
                200,
                json_data={
                    "access_token": access_token,
                    "refresh_token": "refresh-token",
                    "token_type": "Bearer",
                    "expires_in": 7200,
                },
            ),
        ],
    )
    stored: dict[str, str] = {}
    worker = GrokProtocolOauthWorker(log_fn=lambda message: None)
    monkeypatch.setattr(protocol_mailbox, "_utc_now", lambda: now, raising=False)
    monkeypatch.setattr(
        protocol_mailbox, "_cached_consent_action_id", lambda: "stale-action-id"
    )
    monkeypatch.setattr(
        protocol_mailbox,
        "_store_consent_action_id",
        lambda action_id: stored.update(value=action_id),
    )

    result = worker.run_with_session(session)

    # GET authorize, POST consent(失效), GET chunk, POST consent(重试), POST token
    assert [call[0] for call in session.calls] == ["GET", "POST", "GET", "POST", "POST"]
    assert session.calls[1][2]["headers"]["Next-Action"] == "stale-action-id"
    assert session.calls[2][1] == (
        "https://accounts.x.ai/_next/static/chunks/consent.js"
    )
    assert session.calls[3][2]["headers"]["Next-Action"] == fresh_action_id
    assert stored == {"value": fresh_action_id}
    assert result["access_token"] == access_token


def test_consent_raises_when_action_id_cannot_be_resolved(monkeypatch):
    consent_html = '<script src="/_next/static/chunks/consent.js"></script>'
    session = FakeSession(
        (("sso", "read-token"), ("sso-rw", "write-token")),
        responses=[
            FakeResponse(
                200,
                url="https://auth.x.ai/oauth2/consent?request=1",
                text=consent_html,
            ),
            FakeResponse(404, text="Server action not found."),
            # chunk 中不含目标 action，解析失败
            FakeResponse(200, text="// unrelated chunk"),
        ],
    )
    worker = GrokProtocolOauthWorker(log_fn=lambda message: None)
    monkeypatch.setattr(
        protocol_mailbox, "_cached_consent_action_id", lambda: "stale-action-id"
    )

    with pytest.raises(RuntimeError, match="consent action ID"):
        worker.run_with_session(session)


def test_refresh_consent_action_id_is_single_flight(monkeypatch):
    resolve_calls: list[str] = []
    store_calls: list[str] = []
    barrier = threading.Barrier(3)
    cache = {"value": "stale-action-id"}

    def fake_resolve(_session, _html):
        resolve_calls.append(threading.current_thread().name)
        time.sleep(0.05)
        return "fresh-action-id"

    monkeypatch.setattr(protocol_mailbox, "_resolve_consent_action_id", fake_resolve)
    monkeypatch.setattr(
        protocol_mailbox,
        "_cached_consent_action_id",
        lambda: cache["value"],
    )
    monkeypatch.setattr(
        protocol_mailbox,
        "_store_consent_action_id",
        lambda value: store_calls.append(value) or cache.update(value=value),
    )

    results: list[str] = []
    errors: list[BaseException] = []

    def run() -> None:
        try:
            barrier.wait(timeout=2)
            results.append(
                protocol_mailbox._refresh_consent_action_id(
                    object(), "html", "stale-action-id"
                )
            )
        except BaseException as exc:  # noqa: BLE001
            errors.append(exc)

    threads = [threading.Thread(target=run, daemon=True) for _ in range(3)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=3)

    assert errors == []
    assert results == ["fresh-action-id"] * 3
    # 第一个线程解析并写缓存；后两个进锁后直接读到新缓存。
    assert len(resolve_calls) == 1
    assert store_calls == ["fresh-action-id"]


def test_refresh_consent_action_id_handoff_after_failure(monkeypatch):
    resolve_calls: list[str] = []
    store_calls: list[str] = []
    cache = {"value": "stale-action-id"}
    barrier = threading.Barrier(2)

    def fake_resolve(_session, _html):
        resolve_calls.append(threading.current_thread().name)
        if len(resolve_calls) == 1:
            raise RuntimeError("first resolve failed")
        return "fresh-action-id"

    monkeypatch.setattr(protocol_mailbox, "_resolve_consent_action_id", fake_resolve)
    monkeypatch.setattr(
        protocol_mailbox,
        "_cached_consent_action_id",
        lambda: cache["value"],
    )
    monkeypatch.setattr(
        protocol_mailbox,
        "_store_consent_action_id",
        lambda value: store_calls.append(value) or cache.update(value=value),
    )

    results: dict[str, str] = {}
    errors: dict[str, BaseException] = {}

    def run(name: str) -> None:
        try:
            barrier.wait(timeout=2)
            results[name] = protocol_mailbox._refresh_consent_action_id(
                object(), "html", "stale-action-id"
            )
        except BaseException as exc:  # noqa: BLE001
            errors[name] = exc

    t1 = threading.Thread(target=run, args=("a",), daemon=True)
    t2 = threading.Thread(target=run, args=("b",), daemon=True)
    t1.start()
    t2.start()
    t1.join(timeout=3)
    t2.join(timeout=3)

    # 第一个失败后释放锁，第二个接棒成功；失败线程各自报错。
    assert len(resolve_calls) == 2
    assert store_calls == ["fresh-action-id"]
    assert len(results) == 1
    assert set(results.values()) == {"fresh-action-id"}
    assert len(errors) == 1
    assert "first resolve failed" in str(next(iter(errors.values())))


def test_token_metadata_falls_back_to_expires_in(monkeypatch):
    now = datetime(2026, 7, 13, 6, 0, tzinfo=timezone.utc)
    monkeypatch.setattr(protocol_mailbox, "_utc_now", lambda: now)

    result = protocol_mailbox._token_metadata(
        {
            "access_token": "not-a-jwt",
            "refresh_token": "refresh-token",
            "expires_in": 120,
        }
    )

    assert result["expired"] == "2026-07-13T06:02:00Z"
    assert result["last_refresh"] == "2026-07-13T06:00:00Z"


def test_run_with_cookies_rejects_blank_values():
    worker = GrokProtocolOauthWorker(log_fn=lambda message: None)

    with pytest.raises(RuntimeError, match="sso-rw"):
        worker.run_with_cookies(sso="read-token", sso_rw=" ")


@pytest.mark.parametrize(
    ("responses", "message"),
    [
        ([FakeResponse(401, url="https://auth.x.ai/oauth2/authorize")], "authorize HTTP 401"),
        ([FakeResponse(200, url="https://accounts.x.ai/sign-in")], "SSO Cookie 无效"),
        ([FakeResponse(200, url="https://auth.x.ai/unexpected")], "未进入 consent"),
        (
            [
                FakeResponse(200, url="https://auth.x.ai/oauth2/consent"),
                FakeResponse(200, text="no code"),
            ],
            "缺少 code",
        ),
    ],
)
def test_oauth_rejects_invalid_responses(responses, message):
    session = FakeSession((("sso", "read"), ("sso-rw", "write")), responses=responses)
    worker = GrokProtocolOauthWorker(log_fn=lambda value: None)

    with pytest.raises(RuntimeError, match=message):
        worker.run_with_session(session)


@pytest.mark.parametrize(
    "payload",
    [
        {"refresh_token": "refresh-token"},
        {"access_token": "access-token"},
    ],
)
def test_token_metadata_requires_access_and_refresh_tokens(payload):
    with pytest.raises(RuntimeError, match="token 响应缺少"):
        protocol_mailbox._token_metadata(payload)


def test_success_logs_do_not_contain_credentials(monkeypatch):
    now = datetime(2026, 7, 13, 6, 0, tzinfo=timezone.utc)
    access_token = jwt_with_payload({"exp": now.timestamp() + 3600})
    session = FakeSession(
        (("sso", "read-token"), ("sso-rw", "write-token")),
        responses=[
            FakeResponse(200, url="https://auth.x.ai/oauth2/consent"),
            FakeResponse(200, text='1:{"success":true,"code":"auth-code"}'),
            FakeResponse(
                200,
                json_data={
                    "access_token": access_token,
                    "refresh_token": "refresh-token",
                    "expires_in": 3600,
                },
            ),
        ],
    )
    messages = []
    worker = GrokProtocolOauthWorker(log_fn=messages.append)
    monkeypatch.setattr(protocol_mailbox, "_utc_now", lambda: now)

    worker.run_with_session(session)

    combined = "\n".join(messages)
    for secret in ("read-token", "write-token", "auth-code", "refresh-token", access_token):
        assert secret not in combined


def test_mailbox_worker_success_logs_do_not_contain_sso_credentials():
    from contextlib import nullcontext

    from platforms.grok.protocol_signup.models import (
        ProtocolEvent,
        ProtocolRegistrationResult,
    )

    sso = "secret-sso-cookie-value-that-must-never-appear-in-logs"
    messages = []

    class FakeRegistrationClient:
        def register(self, **kwargs):
            kwargs["progress"](ProtocolEvent(stage="extract_sso", message="SSO recovered"))
            return ProtocolRegistrationResult(
                email=kwargs["email"],
                password=kwargs["password"],
                given_name="Given",
                family_name="Family",
                sso=sso,
                sso_rw="write-token",
                metadata={"registration_mode": "protocol"},
            )

    worker = GrokProtocolMailboxWorker(
        captcha_solver=object(),
        log_fn=messages.append,
        client=FakeRegistrationClient(),
        admission_controller=types.SimpleNamespace(slot=nullcontext),
    )

    result = worker.run(
        email="person@example.com",
        password="password",
        otp_callback=lambda: "123456",
    )

    assert result["sso"] == sso
    combined = "\n".join(messages)
    assert sso not in combined
    assert sso[:40] not in combined
