from __future__ import annotations

import json
from unittest.mock import Mock
from types import SimpleNamespace

import pytest
from requests import Response
from requests.cookies import RequestsCookieJar
from sqlmodel import Session

from app.providers import provider_service
from core.schemas import Account
from core.mailbox_context import mailbox_context
from db.database import AccountModel, AccountProviderResourceModel, ProviderDefinitionModel, ProviderSessionModel, engine
from providers.mailbox.base import MailboxAccount, MailboxMessageDetail, MailboxMessagePage
from providers.mailbox.tempmail_lol import TempMailLolMailbox
from providers.mailbox.freemail import FreemailMailbox
from providers.mailbox.moemail import MoeMailMailbox
from providers.mailbox.generic_http import GenericHttpMailbox
from platforms.base import BasePlatform, RegisterConfig


def _response(data: dict | list, status: int = 200):
    result = Response()
    result.status_code = status
    result.url = "https://mail.example.test"
    result._content = json.dumps(data).encode()
    return result


def _enable_provider(monkeypatch, key: str):
    definition = ProviderDefinitionModel(provider_type="mailbox", provider_key=key, label=key, driver_type=key)
    with Session(engine) as session:
        session.add(definition)
        session.commit()
    monkeypatch.setattr(provider_service, "_enabled", lambda kind, requested: (definition, None))


def _session(provider_key: str, email: str, external_id: str, extra: dict):
    item = ProviderSessionModel(
        id=f"test-{provider_key}", api_key_id=None, provider_type="mailbox", provider_key=provider_key,
        external_id=external_id, resource_value=email,
        expires_at=provider_service._now().replace(year=provider_service._now().year + 1),
    )
    item.set_context({"extra": mailbox_context({**extra, "mailbox_provider_key": provider_key}), "before_ids": []})
    with Session(engine) as session:
        session.add(item)
        session.commit()
    provider_service._cache.clear()
    return f"test-{provider_key}"


def test_cold_session_restore_and_context_refresh(monkeypatch):
    provider_key = "test-mailbox"
    with Session(engine) as session:
        session.add(ProviderDefinitionModel(provider_type="mailbox", provider_key=provider_key,
                                            label=provider_key, driver_type="fake"))
        session.commit()

    account = MailboxAccount("restored@example.test", "external-1", {"auth": {"session_token": "old"}})

    class Mailbox:
        def ensure_read_session(self, target):
            target.extra["auth"]["session_token"] = "new"

        def get_current_ids(self, target):
            return set()

        def wait_for_code(self, target, **kwargs):
            assert target.email == account.email
            assert target.external_id == account.external_id
            assert target.extra["auth"]["session_token"] == "new"
            return "123456"

    monkeypatch.setattr(provider_service.provider_factory, "create_saved_mailbox", lambda key: Mailbox())
    handle = _session(provider_key, account.email, account.external_id, account.extra)
    provider_service._cache.clear()
    result = provider_service.wait_mailbox_code(handle, timeout=1)
    assert result["code"] == "123456"
    saved = ProviderSessionModel.model_validate(provider_service._sessions.get(handle))
    assert saved.get_context() == {"extra": {"mailbox_provider_key": provider_key,
                                                "auth": {"session_token": "new"}}, "before_ids": []}


def test_account_resource_context_is_direct_and_cold_restorable(monkeypatch):
    provider_key = "generic_http_mailbox"
    with Session(engine) as session:
        model = AccountModel(platform="fixture", email="resource@example.test", password="pw")
        session.add(model)
        session.commit()
        row = AccountProviderResourceModel(account_id=model.id, provider_type="mailbox", provider_key=provider_key,
                                           resource_id="route-1", resource_value="resource@example.test")
        row.set_credentials({"mailbox_provider_key": provider_key, "metadata": {"route": "inbox"}})
        session.add(row)
        session.commit()
        resource_id = row.id

    class Mailbox:
        def list_messages(self, target, *, limit=20, cursor=None):
            assert target.extra == {"mailbox_provider_key": provider_key, "metadata": {"route": "inbox"}}
            return MailboxMessagePage()

        def get_message(self, target, message_id):
            assert target.extra == {"mailbox_provider_key": provider_key, "metadata": {"route": "inbox"}}
            return MailboxMessageDetail(message_id, subject="Verification", body_text="654321")

    monkeypatch.setattr(provider_service.provider_factory, "create_saved_mailbox", lambda key: Mailbox())
    provider_service._cache.clear()
    assert provider_service.list_mailbox_messages(account_resource_id=resource_id)["items"] == []
    assert provider_service.get_mailbox_message(account_resource_id=resource_id, message_id="message-1")["body_text"] == "654321"
    with Session(engine) as session:
        assert session.get(AccountProviderResourceModel, resource_id).get_credentials() == {
            "mailbox_provider_key": provider_key, "metadata": {"route": "inbox"},
        }


def test_platform_registration_persists_mailbox_resource_contract():
    class Platform(BasePlatform):
        name = "fixture"
        display_name = "Fixture"
        supported_executors = ["protocol"]

        def check_valid(self, account):
            return True

    cases = [
        ("tempmail_lol_api", "token-1", "token@example.test", {}),
        ("moemail_api", "account-1", "moe@example.test", {
            "auth": {"session_token": "session-1", "username": "user-1", "password": "pass-1"},
        }),
        ("freemail_api", "", "free@example.test", {}),
    ]
    for index, (provider_key, external_id, email, extra) in enumerate(cases):
        identity = SimpleNamespace(
            identity_provider="mailbox", email=email,
            mailbox_account=MailboxAccount(email, external_id, {"mailbox_provider_key": provider_key, **extra}),
            oauth_provider="", chrome_user_data_dir="", chrome_cdp_url="", metadata={},
        )
        result = Platform(RegisterConfig(executor_type="protocol"))._attach_identity_metadata(
            Account(platform="fixture", email=email, password="pw"), identity,
        )
        with Session(engine) as session:
            from db.database import save_account

            saved = save_account(result)
            row = session.exec(
                __import__("sqlmodel").select(AccountProviderResourceModel).where(
                    AccountProviderResourceModel.account_id == saved.id,
                )
            ).one()
            assert row.provider_key == provider_key
            assert row.resource_id == external_id
            assert row.resource_value == email
            assert row.get_credentials() == {"mailbox_provider_key": provider_key, **extra}


def test_tempmail_lol_token_session_cold_restore(monkeypatch):
    key = "tempmail_lol_api"
    _enable_provider(monkeypatch, key)
    post = Mock(return_value=_response({"address": "token@example.test", "token": "inbox-token"}))
    get = Mock(return_value=_response({"emails": [{"id": "message-1", "subject": "Welcome", "body": "123456"}]}))
    monkeypatch.setattr("requests.post", post)
    monkeypatch.setattr("requests.get", get)
    initial = TempMailLolMailbox(api_url="https://mail.example.test")
    monkeypatch.setattr(provider_service.provider_factory, "create_saved_mailbox", lambda provider_key: initial)
    monkeypatch.setattr(provider_service.provider_factory, "create_mailbox", lambda provider_key: initial)

    allocated = provider_service.allocate_mailbox(provider_key=key)
    assert allocated["email"] == "token@example.test"
    assert post.call_count == 1
    provider_service._cache.clear()
    del initial
    restored = TempMailLolMailbox(api_url="https://mail.example.test")
    monkeypatch.setattr(provider_service.provider_factory, "create_saved_mailbox", lambda provider_key: restored)
    row, (client, account, _) = provider_service._load(allocated["mailbox_id"], None, "mailbox")
    assert client is restored and account == MailboxAccount("token@example.test", "inbox-token", {"mailbox_provider_key": key})
    assert restored.list_messages(account).items[0].id == "message-1"
    assert post.call_count == 1
    assert all(call.kwargs["params"] == {"token": "inbox-token"} for call in get.call_args_list)


def test_freemail_session_and_resource_cold_restore_without_generate(monkeypatch):
    key = "freemail_api"
    _enable_provider(monkeypatch, key)
    calls = []

    def request(session, method, url, **kwargs):
        calls.append((method, url, dict(session.headers)))
        if url.endswith("/api/generate"):
            return _response({"email": "free@example.test"})
        assert url.endswith("/api/emails")
        assert kwargs["params"]["mailbox"] == "free@example.test"
        return _response([{"id": "message-1", "subject": "Welcome", "text": "654321"}])

    monkeypatch.setattr("requests.Session.request", lambda session, method, url, **kwargs: request(session, method, url, **kwargs))
    initial = FreemailMailbox("https://mail.example.test", admin_token="admin-secret")
    monkeypatch.setattr(provider_service.provider_factory, "create_saved_mailbox", lambda provider_key: initial)
    monkeypatch.setattr(provider_service.provider_factory, "create_mailbox", lambda provider_key: initial)
    allocated = provider_service.allocate_mailbox(provider_key=key)
    assert allocated["email"] == "free@example.test"
    provider_service._cache.clear()
    del initial

    restored = FreemailMailbox("https://mail.example.test", admin_token="admin-secret")
    assert restored._session is None
    monkeypatch.setattr(provider_service.provider_factory, "create_saved_mailbox", lambda provider_key: restored)
    row, (client, account, _) = provider_service._load(allocated["mailbox_id"], None, "mailbox")
    assert client is restored and restored._session is None
    assert restored.list_messages(account).items[0].id == "message-1"
    assert restored._session is not None
    assert restored._session.headers["Authorization"] == "Bearer admin-secret"

    with Session(engine) as session:
        model = AccountModel(platform="fixture", email=account.email, password="pw")
        session.add(model)
        session.commit()
        resource = AccountProviderResourceModel(account_id=model.id, provider_type="mailbox", provider_key=key,
                                                resource_id="", resource_value=account.email)
        resource.set_credentials({"mailbox_provider_key": key})
        session.add(resource)
        session.commit()
        resource_id = resource.id
    provider_service._cache.clear()
    resource_mailbox = FreemailMailbox("https://mail.example.test", admin_token="admin-secret")
    monkeypatch.setattr(provider_service.provider_factory, "create_saved_mailbox", lambda provider_key: resource_mailbox)
    resource_mailbox, resource_account, resolved_key = provider_service._account_resource_mailbox(resource_id)
    assert resource_account.email == "free@example.test" and resource_mailbox._session is None
    assert resource_mailbox.list_messages(resource_account).items[0].id == "message-1"
    assert resolved_key == key
    assert sum(url.endswith("/api/generate") for _, url, _ in calls) == 1
    assert all(headers.get("Authorization") == "Bearer admin-secret" for _, _, headers in calls)


@pytest.fixture
def moemail_http(monkeypatch):
    state = {"register": 0, "generate": 0, "logins": [], "reads": []}

    class Session:
        def __init__(self):
            self.cookies = RequestsCookieJar()

        def get(self, url, **kwargs):
            if url.endswith("/api/auth/csrf"):
                return _response({"csrfToken": "csrf"})
            if url.endswith("/api/config"):
                return _response({"emailDomains": "example.test"})
            token = next((cookie.value for cookie in self.cookies if "session-token" in cookie.name), "")
            state["reads"].append((url, token))
            status = 401 if state.get("expire_once") and token == state["expire_once"] else 200
            if status == 401:
                state["expire_once"] = ""
            return _response({"messages": [{"id": "message-1", "subject": "Welcome",
                                             "content": "Your code is 123456",
                                             "verification_code": "123456"}]}, status)

        def post(self, url, **kwargs):
            if url.endswith("/api/auth/register"):
                state["register"] += 1
                return _response({"ok": True})
            if url.endswith("/api/emails/generate"):
                state["generate"] += 1
                return _response({"id": "moe-box", "email": "moe@example.test"})
            if url.endswith("/api/auth/callback/credentials"):
                from urllib.parse import parse_qs

                credentials = parse_qs(kwargs["data"])
                username, password = credentials["username"][0], credentials["password"][0]
                state["logins"].append((username, password))
                token = f"token-{len(state['logins'])}"
                self.cookies.set("authjs.session-token", token)
                return _response({})
            raise AssertionError(url)

    monkeypatch.setattr(MoeMailMailbox, "_new_session", lambda self: Session())
    return state


def test_moemail_automatic_account_session_and_resource_cold_restore_refresh(monkeypatch, moemail_http):
    key = "moemail_api"
    _enable_provider(monkeypatch, key)
    initial = MoeMailMailbox("https://mail.example.test")
    monkeypatch.setattr(provider_service.provider_factory, "create_saved_mailbox", lambda provider_key: initial)
    monkeypatch.setattr(provider_service.provider_factory, "create_mailbox", lambda provider_key: initial)
    allocated = provider_service.allocate_mailbox(provider_key=key)
    assert allocated["email"] == "moe@example.test"
    session_row = provider_service._sessions.get(allocated["mailbox_id"])
    original_context = session_row.get_context()["extra"]
    assert original_context["auth"]["session_token"] == "token-1"
    assert moemail_http["register"] == 1
    with Session(engine) as session:
        model = AccountModel(platform="fixture", email=allocated["email"], password="pw")
        session.add(model)
        session.commit()
        resource = AccountProviderResourceModel(account_id=model.id, provider_type="mailbox", provider_key=key,
                                                resource_id=allocated["external_id"], resource_value=allocated["email"])
        resource.set_credentials(original_context)
        session.add(resource)
        session.commit()
        resource_id = resource.id

    provider_service._cache.clear()
    del initial
    restored = MoeMailMailbox("https://mail.example.test")
    monkeypatch.setattr(provider_service.provider_factory, "create_saved_mailbox", lambda provider_key: restored)
    row, (client, account, _) = provider_service._load(allocated["mailbox_id"], None, "mailbox")
    assert client is restored and restored._session is None
    assert restored.list_messages(account).items[0].id == "message-1"
    assert moemail_http["register"] == 1
    assert moemail_http["reads"][-1] == ("https://mail.example.test/api/emails/moe-box", "token-1")

    moemail_http["expire_once"] = "token-1"
    provider_service.wait_mailbox_code(allocated["mailbox_id"], timeout=1, ignore_existing=False,
                                       use_stored_before_ids=False)
    persisted = provider_service._sessions.get(allocated["mailbox_id"]).get_context()["extra"]
    assert persisted["auth"]["session_token"] == "token-2"
    assert moemail_http["register"] == 1

    provider_service._cache.clear()
    moemail_http["expire_once"] = "token-1"
    resource_driver = MoeMailMailbox("https://mail.example.test")
    monkeypatch.setattr(provider_service.provider_factory, "create_saved_mailbox", lambda provider_key: resource_driver)
    messages = provider_service.list_mailbox_messages(account_resource_id=resource_id)
    assert messages["items"][0]["id"] == "message-1"
    assert provider_service.get_mailbox_message(account_resource_id=resource_id, message_id="message-1")["body_text"] == "Your code is 123456"
    with Session(engine) as session:
        assert session.get(AccountProviderResourceModel, resource_id).get_credentials()["auth"]["session_token"] == "token-3"
    assert moemail_http["register"] == 1


def test_moemail_direct_login_is_persisted_and_cold_restored(monkeypatch, moemail_http):
    key = "moemail_api"
    _enable_provider(monkeypatch, key)
    with Session(engine) as session:
        item = ProviderSessionModel(id="direct-moe", api_key_id=None, provider_type="mailbox", provider_key=key,
                                    external_id="moe-box", resource_value="moe@example.test",
                                    expires_at=provider_service._now().replace(year=provider_service._now().year + 1))
        item.set_context({"extra": {"mailbox_provider_key": key}, "before_ids": []})
        session.add(item)
        session.commit()
    initial = MoeMailMailbox("https://mail.example.test", username="direct-user", password="direct-pass")
    account = MailboxAccount("moe@example.test", "moe-box", {"mailbox_provider_key": key})
    provider_service._ensure_mailbox_read_auth(
        initial, account,
        lambda: provider_service._persist_mailbox_context("direct-moe", account, set()),
    )
    assert account.extra["auth"]["session_token"] == "token-1"
    assert provider_service._sessions.get("direct-moe").get_context()["extra"] == {
        "mailbox_provider_key": key, "auth": {"session_token": "token-1"},
    }

    provider_service._cache.clear()
    del initial
    restored = MoeMailMailbox("https://mail.example.test")
    monkeypatch.setattr(provider_service.provider_factory, "create_saved_mailbox", lambda provider_key: restored)
    _, (client, recovered, _) = provider_service._load("direct-moe", None, "mailbox")
    assert client is restored and restored._session is None
    assert restored.list_messages(recovered).items[0].id == "message-1"
    assert recovered.email == "moe@example.test" and recovered.external_id == "moe-box"
    assert moemail_http["logins"] == [("direct-user", "direct-pass")]
    assert moemail_http["register"] == moemail_http["generate"] == 0


def test_generic_http_metadata_pipeline_context_cold_restore(monkeypatch):
    key = "generic_http_mailbox"
    _enable_provider(monkeypatch, key)
    base = "https://generic.example.test"
    pipeline = {
        "email_mode": "generate",
        "create_email": {"method": "POST", "path": "/create", "extract": {
            "email": "address", "external_id": "id", "namespace": "namespace",
        }},
        "list_emails": {"path": "/{namespace}/{external_id}", "params": {"address": "{email}"}},
        "response_list_path": "messages", "response_id_field": "id",
    }
    requests = Mock()

    def request(session, method, url, **kwargs):
        requests.call_args_list.append(MockCall(method, url, kwargs))
        if url.endswith("/create"):
            return _response({"address": "generic@example.test", "id": "box-1", "namespace": "tenant-a"})
        assert url.endswith("/tenant-a/box-1")
        return _response({"messages": [{"id": "message-1", "subject": "Welcome"}]})

    class MockCall:
        def __init__(self, method, url, kwargs):
            self.method, self.url, self.kwargs = method, url, kwargs

    monkeypatch.setattr("requests.Session.request", lambda session, method, url, **kwargs: request(session, method, url, **kwargs))
    initial = GenericHttpMailbox(pipeline, {"api_url": base})
    monkeypatch.setattr(provider_service.provider_factory, "create_saved_mailbox", lambda provider_key: initial)
    monkeypatch.setattr(provider_service.provider_factory, "create_mailbox", lambda provider_key: initial)
    allocated = provider_service.allocate_mailbox(provider_key=key)
    assert allocated["email"] == "generic@example.test"
    saved_context = provider_service._sessions.get(allocated["mailbox_id"]).get_context()["extra"]
    assert saved_context["metadata"] == {"namespace": "tenant-a"}

    provider_service._cache.clear()
    del initial
    restored = GenericHttpMailbox(pipeline, {"api_url": base})
    monkeypatch.setattr(provider_service.provider_factory, "create_saved_mailbox", lambda provider_key: restored)
    _, (client, account, _) = provider_service._load(allocated["mailbox_id"], None, "mailbox")
    assert client is restored and account.extra["metadata"] == {"namespace": "tenant-a"}
    assert restored.list_messages(account).items[0].id == "message-1"
    assert requests.call_args_list[0].url.endswith("/create")
    assert sum(call.url.endswith("/create") for call in requests.call_args_list) == 1
