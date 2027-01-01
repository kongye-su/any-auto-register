"""Simulated upstream coverage for email-address mailbox drivers."""
from __future__ import annotations

from email.utils import formatdate
from unittest.mock import Mock

import pytest

from providers.mailbox.aitre import AitreMailbox
from providers.mailbox.base import MailboxAccount, MailboxMessageNotFoundError
from providers.mailbox.cfworker import CFWorkerMailbox
from providers.mailbox.freemail import FreemailMailbox


class FakeResponse:
    def __init__(self, payload, status_code=200, headers=None):
        self.payload = payload
        self.status_code = status_code
        self.headers = headers or {}

    def json(self):
        return self.payload

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")


class FakeSession:
    def __init__(self, responses):
        self.responses = list(responses)
        self.headers = {}
        self.proxies = {}
        self.calls = []
        self.cookies = Mock()

    def request(self, method, url, **kwargs):
        self.calls.append((method, url, kwargs))
        if not self.responses:
            raise AssertionError(f"unexpected request {url}")
        return self.responses.pop(0)

    def get(self, url, **kwargs):
        return self.request("GET", url, **kwargs)

    def post(self, url, **kwargs):
        return self.request("POST", url, **kwargs)


def raw_mail(message_id="cf-1", recipient="user@example.test"):
    return f"From: sender@example.test\r\nTo: {recipient}\r\nSubject: Verification\r\nDate: {formatdate(1780000000, localtime=False)}\r\nContent-Type: text/plain; charset=utf-8\r\n\r\nYour code is 123456\r\n"


@pytest.mark.parametrize("driver", ["aitre", "cfworker", "freemail"])
def test_email_only_drivers_acquire_and_read_without_external_id(monkeypatch, driver):
    if driver == "aitre":
        mailbox = AitreMailbox("configured@example.test", "https://aitre.test")
        session = Mock(get=Mock(return_value=FakeResponse({"emails": [
            {"id": "1", "subject": "Verify", "from": "sender@example.test", "preview": "Code", "content": "code 123456"},
        ]})))
        monkeypatch.setattr("requests.get", session.get)
        account = mailbox.acquire_mailbox()
        assert account.external_id == ""
        assert account.extra == {}
        page = mailbox.list_messages(account)
        detail = mailbox.get_message(account, "1")
        assert detail.body_text == "code 123456"
    elif driver == "cfworker":
        mailbox = CFWorkerMailbox("https://cf.test", "{{SECRET_5zta7pyb}}")
        session = Mock(get=Mock(return_value=FakeResponse({"results": [
            {"id": "1", "raw": raw_mail(), "preview": "Code"},
        ]})))
        monkeypatch.setattr("requests.get", session.get)
        account = MailboxAccount("user@example.test")
        assert account.external_id == ""
        page = mailbox.list_messages(account)
        detail = mailbox.get_message(account, "1")
        assert "123456" in detail.body_text
        assert detail.body_html == ""
    else:
        mailbox = FreemailMailbox("https://freemail.test", admin_token="{{SECRET_4bw6j6tk}}")
        session = Mock(get=Mock(return_value=FakeResponse([{
            "id": 1, "subject": "Verify", "sender": "sender@example.test", "preview": "Code",
            "text": "Original text", "html": "<p>Original HTML</p>", "verification_code": "654321",
        }])))
        monkeypatch.setattr("requests.Session", lambda: session)
        account = MailboxAccount("user@example.test")
        assert account.external_id == ""
        page = mailbox.list_messages(account)
        detail = mailbox.get_message(account, "1")
        assert detail.metadata["verification_code"] == "654321"
        assert detail.body_text == "Original text"
        assert detail.body_html == "<p>Original HTML</p>"

    assert page.items[0].id == "1"
    assert page.items[0].received_at is None or "T" in page.items[0].received_at
    assert len(page.items) == 1
    with pytest.raises(MailboxMessageNotFoundError):
        mailbox.get_message(account, "missing")


@pytest.mark.parametrize("driver", ["aitre", "cfworker", "freemail"])
def test_email_driver_upstream_failures_are_not_empty_mailboxes(monkeypatch, driver):
    response = FakeResponse({"error": "upstream failed"}, status_code=502)
    if driver == "aitre":
        mailbox = AitreMailbox("user@example.test")
        monkeypatch.setattr("requests.get", lambda *args, **kwargs: response)
    elif driver == "cfworker":
        mailbox = CFWorkerMailbox("https://cf.test", "{{SECRET_5zta7pyb}}")
        monkeypatch.setattr("requests.get", lambda *args, **kwargs: response)
    else:
        session = FakeSession([response])
        mailbox = FreemailMailbox("https://freemail.test", admin_token="{{SECRET_4bw6j6tk}}")
        monkeypatch.setattr("requests.Session", lambda: session)
    with pytest.raises(RuntimeError, match="HTTP 502"):
        mailbox.list_messages(MailboxAccount("user@example.test"))


def test_cfworker_allocates_without_persisting_provider_settings(monkeypatch):
    session = Mock(post=Mock(return_value=FakeResponse({"email": "allocated@worker.test", "token": "{{SECRET_6j7hv9ac}}"})))
    monkeypatch.setattr("requests.post", session.post)
    mailbox = CFWorkerMailbox("https://cf.test", "{{SECRET_5zta7pyb}}", domain="worker.test", fingerprint="fp")

    account = mailbox.acquire_mailbox()

    assert (account.email, account.external_id, account.extra) == ("allocated@worker.test", "", {})
    assert session.post.call_args.kwargs["json"]["domain"] == "worker.test"
    assert session.post.call_args.kwargs["headers"]["x-admin-auth"] == "{{SECRET_5zta7pyb}}"


@pytest.mark.parametrize("auth_mode", ["admin_token", "username_password"])
@pytest.mark.parametrize("read_method", ["list", "detail", "snapshot"])
def test_freemail_cold_read_uses_existing_authenticated_session_without_generation(monkeypatch, auth_mode, read_method):
    token = "{{SECRET_4bw6j6tk}}"
    data = [{"id": 1, "subject": "Verify", "text": "Original body", "verification_code": "123456"}]
    login = FakeResponse({"success": True})
    responses = ([FakeResponse(data)] if auth_mode == "admin_token" else [login, FakeResponse(data)])
    session = FakeSession(responses)
    monkeypatch.setattr("requests.Session", lambda: session)
    kwargs = {"admin_token": token} if auth_mode == "admin_token" else {"username": "mailbox-user", "password": "mailbox-password"}
    mailbox = FreemailMailbox("https://freemail.test", **kwargs)
    assert mailbox._session is None
    account = MailboxAccount("user@example.test")

    if read_method == "list":
        result = mailbox.list_messages(account)
        assert result.items[0].id == "1"
    elif read_method == "detail":
        result = mailbox.get_message(account, "1")
        assert result.body_text == "Original body"
    else:
        assert mailbox.get_current_ids(account) == {"1"}

    methods = [call[0] for call in session.calls]
    urls = [call[1] for call in session.calls]
    assert all("/api/generate" not in url for url in urls)
    assert urls.count("https://freemail.test/api/emails") == 1
    if auth_mode == "admin_token":
        assert urls == ["https://freemail.test/api/emails"]
        assert session.headers["Authorization"] == f"Bearer {token}"
    else:
        assert methods == ["POST", "GET"]
        assert "https://freemail.test/api/login" in urls
        assert urls[-1] == "https://freemail.test/api/emails"
        login = next(call for call in session.calls if call[1].endswith("/api/login"))
        assert login[2]["json"]["username"] == "mailbox-user"
        assert "password" in login[2]["json"]
    assert mailbox._session is session


def test_freemail_generation_requires_and_reuses_authentication(monkeypatch):
    session = FakeSession([FakeResponse({"success": True}), FakeResponse({"email": "new@example.test"})])
    monkeypatch.setattr("requests.Session", lambda: session)
    mailbox = FreemailMailbox("https://freemail.test", username="mailbox-user", password="mailbox-password")

    account = mailbox.acquire_mailbox()

    assert account.email == "new@example.test"
    assert [call[1] for call in session.calls] == ["https://freemail.test/api/login", "https://freemail.test/api/generate"]


@pytest.mark.parametrize("config", [
    {},
    {"username": "mailbox-user"},
])
def test_freemail_missing_or_incomplete_auth_fails_without_generation(monkeypatch, config):
    session_factory = Mock()
    monkeypatch.setattr("requests.Session", session_factory)
    mailbox = FreemailMailbox("https://freemail.test", **config)

    with pytest.raises(RuntimeError):
        mailbox.list_messages(MailboxAccount("user@example.test"))
    assert session_factory.call_count == 0


def test_freemail_login_failure_is_explicit_and_does_not_generate(monkeypatch):
    session = FakeSession([FakeResponse({"success": False, "error": "invalid credentials"})])
    monkeypatch.setattr("requests.Session", lambda: session)
    mailbox = FreemailMailbox("https://freemail.test", username="mailbox-user", password="mailbox-password")

    with pytest.raises(RuntimeError):
        mailbox.get_current_ids(MailboxAccount("user@example.test"))
    assert [call[1] for call in session.calls] == ["https://freemail.test/api/login"]
    assert mailbox._session is None
