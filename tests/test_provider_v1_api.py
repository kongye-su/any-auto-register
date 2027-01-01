import inspect
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from pydantic import BaseModel
from sqlmodel import Session

import main
from api import provider_v1
from app.providers import api_keys, provider_service
from db.database import ProviderDefinitionModel, ProviderSessionModel, engine
from db.provider_sessions_repository import ProviderSessionsRepository
from db.provider_settings_repository import ProviderSettingsRepository


@pytest.fixture(autouse=True)
def isolated(monkeypatch):
    monkeypatch.delenv("APP_PASSWORD", raising=False)
    monkeypatch.setattr(api_keys, "_last_touched", {})
    with provider_service._lock:
        provider_service._cache.clear()


@pytest.fixture
def http():
    return TestClient(main.app)


def key(http, scopes=None):
    return http.post("/api/api-keys", json={"name": "services", "scopes": scopes or ["*"]}).json()["api_key"]


def headers(api_key):
    return {"X-API-Key": api_key}


def setup_provider(kind, provider_key, monkeypatch, driver="fake"):
    with Session(engine, expire_on_commit=False) as session:
        definition = ProviderDefinitionModel(provider_type=kind, provider_key=provider_key, label=provider_key, driver_type=driver)
        session.add(definition)
        session.commit()
    ProviderSettingsRepository().save(definition_id=definition.id, display_name=provider_key, enabled=True,
                                      is_default=True, config={}, auth={})
    return definition


def test_routes_are_sync_and_gateway_errors_are_structured(http):
    routes = provider_v1.router.routes
    assert len(routes) == 12
    assert all(not inspect.iscoroutinefunction(route.endpoint) for route in routes)
    assert all(issubclass(route.response_model, BaseModel) for route in routes)
    token = key(http)
    response = http.post("/v1/mailbox/accounts", headers=headers(token), json={"action": "allocate", "provider_key": "missing"})
    assert (response.status_code, response.json()["code"]) == (503, "PROVIDER_UNAVAILABLE")
    assert response.headers["X-Request-Id"] == response.json()["request_id"]
    response = http.post("/v1/vision/answers", headers=headers(token), json={"action": "answer", "prompt": "x", "images": []})
    assert (response.status_code, response.json()["code"]) == (400, "BAD_REQUEST")


def test_removed_routes_return_not_found(http):
    auth = headers(key(http))
    for path in ("/v1/sms/activations/example/cancel", "/v1/proxy/acquire", "/v1/vision/answer"):
        response = http.post(path, headers=auth, follow_redirects=False)
        assert (response.status_code, response.json()["code"]) == (404, "NOT_FOUND"), path


def test_mailbox_allocate_persist_wait_rebuild_and_ownership(http, monkeypatch):
    setup_provider("mailbox", "mail-one", monkeypatch)
    class Mailbox:
        provider_key = "mail-one"
        def acquire_mailbox(self): return type("Account", (), {"email": "m@example.test", "external_id": "external", "extra": {"mailbox_provider_key": "mail-one"}})()
        def get_current_ids(self, account): return {"old"}
        def wait_for_code(self, account, **kwargs): return "123456"
    mailbox = Mailbox()
    monkeypatch.setattr(provider_service.provider_factory, "create_saved_mailbox", lambda key: mailbox)
    monkeypatch.setattr(provider_service.provider_factory, "create_mailbox", lambda key: mailbox)
    one, two = key(http), key(http)
    alloc_resp = http.post("/v1/mailbox/accounts", headers=headers(one), json={"action": "allocate", "provider_key": "mail-one"})
    assert alloc_resp.status_code == 201
    result = alloc_resp.json()
    assert set(result) == {"mailbox_id", "email", "provider_key", "expires_at"}
    assert result["provider_key"] == "mail-one"
    alloc_logs = __import__("app.providers.provider_api_logs", fromlist=["list_logs"]).list_logs(
        request_id=alloc_resp.headers["X-Request-Id"],
    )["items"]
    assert len(alloc_logs) == 1 and alloc_logs[0]["session_id"] == result["mailbox_id"]
    saved = ProviderSessionsRepository().get(result["mailbox_id"])
    assert saved.get_context() == {"extra": {"mailbox_provider_key": "mail-one"}, "before_ids": ["old"]}
    wrong = http.post(f"/v1/mailbox/accounts/{result['mailbox_id']}/wait-code", headers=headers(two), json={"action": "wait_code"})
    assert (wrong.status_code, wrong.json()["code"]) == (404, "HANDLE_NOT_FOUND")
    with provider_service._lock: provider_service._cache.clear()
    waited = http.post(f"/v1/mailbox/accounts/{result['mailbox_id']}/wait-code", headers=headers(one), json={"action": "wait_code"})
    assert waited.json() == {"code": "123456"}
    assert ProviderSessionsRepository().get(result["mailbox_id"]).get_result() == {"code": "123456"}


def test_mailbox_explicit_provider_timeout_and_link_unsupported(http, monkeypatch):
    setup_provider("mailbox", "mail-two", monkeypatch)
    class Mailbox:
        def acquire_mailbox(self): return type("Account", (), {"email": "a@b.test", "external_id": "id", "extra": {}})()
        def get_current_ids(self, account): return set()
        def wait_for_code(self, *args, **kwargs): raise TimeoutError()
        def wait_for_link(self, *args, **kwargs): raise NotImplementedError()
    mailbox = Mailbox()
    monkeypatch.setattr(provider_service.provider_factory, "create_saved_mailbox", lambda key: mailbox if key == "mail-two" else pytest.fail("explicit fallback"))
    token = key(http)
    result = http.post("/v1/mailbox/accounts", headers=headers(token), json={"provider_key": "mail-two"}).json()
    for endpoint, code, status in (("wait-code", "PROVIDER_TIMEOUT", 504), ("wait-link", "PROVIDER_UNSUPPORTED", 501)):
        response = http.post(f"/v1/mailbox/accounts/{result['mailbox_id']}/{endpoint}", headers=headers(token), json={})
        assert (response.status_code, response.json()["code"]) == (status, code)
    response = http.post(f"/v1/mailbox/accounts/{result['mailbox_id']}/wait-code", headers=headers(token), json={"timeout": 181})
    assert (response.status_code, response.json()["code"]) == (400, "BAD_REQUEST")


@pytest.mark.parametrize("method,body,result", [("solve_turnstile", {"page_url": "https://x", "site_key": "s"}, "token"), ("solve_image", {"image_b64": "YWJj"}, "text")])
def test_captcha_routes_and_redaction(http, monkeypatch, method, body, result):
    setup_provider("captcha", "captcha-one", monkeypatch)
    class Solver:
        def ensure_ready(self): pass
        def solve_turnstile(self, *args): return "solved"
        def solve_image(self, *args): return "solved"
    monkeypatch.setattr(provider_service.provider_factory, "create_captcha_solver", lambda *args: Solver())
    response = http.post("/v1/captcha/" + ("turnstile" if method == "solve_turnstile" else "image"), headers=headers(key(http, ["captcha"])), json=body)
    assert response.json()[result] == "solved"
    log = __import__("app.providers.provider_api_logs", fromlist=["list_logs"]).list_logs(request_id=response.headers["X-Request-Id"])["items"][0]
    assert "image_b64" not in str(log["request_summary"])


def test_sms_lifecycle_and_owner(http, monkeypatch):
    setup_provider("sms", "sms-one", monkeypatch)
    class Sms:
        def get_number(self, **kwargs): return type("Activation", (), {"activation_id": "upstream", "phone_number": "+100", "country": "US", "metadata": {}})()
        def get_code(self, *args, **kwargs): return "654321"
        def report_success(self, activation): self.completed = activation
        def cancel(self, activation): self.cancelled = activation
    sms = Sms()
    monkeypatch.setattr(provider_service.provider_factory, "create_configured_provider", lambda *args: sms)
    one, two = key(http), key(http)
    response = http.post("/v1/sms/activations", headers=headers(one), json={"service": "x"})
    assert response.status_code == 201
    rented = response.json()
    assert set(rented) == {"id", "phone_number", "country", "provider_key", "expires_at"}
    wrong = http.post(f"/v1/sms/activations/{rented['id']}/wait-code", headers=headers(two), json={})
    assert (wrong.status_code, wrong.json()["code"]) == (404, "HANDLE_NOT_FOUND")
    with provider_service._lock: provider_service._cache.clear()
    assert http.post(f"/v1/sms/activations/{rented['id']}/wait-code", headers=headers(one), json={}).json() == {"code": "654321"}
    done = http.post(f"/v1/sms/activations/{rented['id']}/complete", headers=headers(one), json={})
    row = ProviderSessionsRepository().get(rented["id"])
    assert done.json() == {"ok": True} and row.status == "completed" and row.closed_at
    cancelled = http.post("/v1/sms/activations", headers=headers(one), json={"service": "x"}).json()
    stopped = http.delete(f"/v1/sms/activations/{cancelled['id']}", headers=headers(one))
    assert stopped.status_code == 200 and sms.cancelled == "upstream"
    cancelled_row = ProviderSessionsRepository().get(cancelled["id"])
    assert stopped.json() == {"ok": True} and cancelled_row.status == "cancelled" and cancelled_row.closed_at
    monkeypatch.setattr(sms, "get_code", lambda *args, **kwargs: (_ for _ in ()).throw(TimeoutError()))
    rented = http.post("/v1/sms/activations", headers=headers(one), json={"service": "x"}).json()
    timed_out = http.post(f"/v1/sms/activations/{rented['id']}/wait-code", headers=headers(one), json={})
    assert (timed_out.status_code, timed_out.json()["code"]) == (504, "PROVIDER_TIMEOUT")


def test_proxy_and_vision_contracts(http, monkeypatch):
    setup_provider("proxy", "proxy-one", monkeypatch)
    setup_provider("vision", "vision-one", monkeypatch)
    monkeypatch.setattr(provider_service.provider_factory, "create_proxy_provider", lambda key: type("Proxy", (), {"get_proxy": lambda self: "http://proxy"})())
    monkeypatch.setattr(provider_service.provider_factory, "list_enabled_vision_providers", lambda extra: [type("Vision", (), {"provider_key": "vision-one", "answer_images": lambda self, **kwargs: {"answer": 2, "raw": "ok"}})()])
    token = key(http, ["proxy", "vision"])
    lease = http.post("/v1/proxies/leases", headers=headers(token), json={"provider_key": "proxy-one"})
    assert lease.status_code == 200
    assert lease.json() == {"proxy_url": "http://proxy", "source": "proxy-one"}
    answer = http.post("/v1/vision/answers", headers=headers(token), json={"prompt": "choose", "images": ["YWJj"]})
    assert answer.status_code == 200
    assert answer.json() == {"answer": 2, "raw": "ok", "error": "", "provider_key": "vision-one"}
    response = http.post("/v1/vision/answers", headers=headers(token), json={"prompt": "choose", "images": ["super-secret-base64"]})
    log = __import__("app.providers.provider_api_logs", fromlist=["list_logs"]).list_logs(request_id=response.headers["X-Request-Id"])["items"][0]
    assert "images" not in str(log["request_summary"])
    for timeout in (121, True, "60"):
        response = http.post("/v1/vision/answers", headers=headers(token), json={"prompt": "x", "images": ["a"], "timeout": timeout})
        assert (response.status_code, response.json()["code"]) == (400, "BAD_REQUEST")


def test_proxy_static_fallback_and_empty_pool(http, monkeypatch):
    monkeypatch.setattr(provider_service, "_settings", type("Settings", (), {"list_enabled": lambda self, kind: []})())
    monkeypatch.setattr(provider_service, "ProxiesRepository", lambda: type("Repo", (), {"list": lambda self: [type("Proxy", (), {"is_active": True, "url": "http://static"})()]})())
    path = "/v1/proxies/leases"
    denied = http.post(path, headers=headers(key(http, ["vision"])))
    assert (denied.status_code, denied.json()["code"]) == (403, "SCOPE_FORBIDDEN")
    auth = headers(key(http, ["proxy"]))
    for response in (http.post(path, headers=auth), http.post(path, headers=auth, json={})):
        assert response.status_code == 200
        assert response.json() == {"proxy_url": "http://static", "source": "static_pool"}
    assert http.post(path, headers=auth, json={"action": "rent"}).status_code == 400
    assert http.post(path, headers=auth, json={"allow_static_fallback": False}).status_code == 503
    monkeypatch.setattr(provider_service, "ProxiesRepository", lambda: type("Repo", (), {"list": lambda self: []})())
    empty = http.post(path, headers=auth)
    assert (empty.status_code, empty.json()["code"]) == (503, "PROVIDER_UNAVAILABLE")


def test_captcha_upstream_error_and_oversized_image_request(http, monkeypatch):
    setup_provider("captcha", "captcha-two", monkeypatch)
    class Solver:
        def ensure_ready(self): pass
        def solve_image(self, image): raise RuntimeError("upstream unavailable")
    monkeypatch.setattr(provider_service.provider_factory, "create_captcha_solver", lambda *args: Solver())
    token = key(http, ["captcha"])
    response = http.post("/v1/captcha/image", headers=headers(token), json={"image_b64": "payload"})
    assert (response.status_code, response.json()["code"]) == (502, "PROVIDER_UPSTREAM_ERROR")
    monkeypatch.setattr(provider_v1, "MAX_BODY_BYTES", 64)
    response = http.post("/v1/captcha/image", headers=headers(token), json={"image_b64": "x" * 100})
    assert (response.status_code, response.json()["code"]) == (413, "REQUEST_BODY_TOO_LARGE")


def test_expired_mailbox_marks_session_closed(http, monkeypatch):
    setup_provider("mailbox", "mail-three", monkeypatch)
    row = ProviderSessionModel(id="mbx_expired", api_key_id=None, provider_type="mailbox", provider_key="mail-three",
        external_id="e", resource_value="e@test", expires_at=datetime.now(timezone.utc)-timedelta(seconds=1))
    ProviderSessionsRepository().create(row)
    with pytest.raises(provider_service.ProviderHandleNotFoundError): provider_service._load(row.id, None, "mailbox")
    expired = ProviderSessionsRepository().get(row.id)
    assert expired.status == "expired" and expired.closed_at
