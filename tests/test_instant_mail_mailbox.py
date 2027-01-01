from types import SimpleNamespace
from urllib.parse import unquote, urlsplit

import pytest
import requests

from providers import get_provider_class
from providers.mailbox.base import MailboxAccount, MailboxMessageNotFoundError, MailboxMessageSummary
from providers.mailbox.instant_mail import InstantMailMailbox


def upstream(payload, status=200):
    return SimpleNamespace(ok=status < 400, status_code=status, json=lambda: payload, text="")


def test_hd_cipher_matches_reference_client_fixtures():
    assert InstantMailMailbox._encode_str({"email": "demo@example.test"}) == (
        "x0nI0NXZ0bSZqzX5hhXZA9W5lRmI6IC5pFW5lJye"
    )
    response_cipher = (
        "x0XZ1JHd6IycBV2YjV3ciwiIuV2ovRXLlJXd0hXomJiOiQWoiwiI0NXZ0bSZqzX5hhXZA9W5lRmI6IC5pFW5lJye"
    )
    assert InstantMailMailbox._decode_str(response_cipher) == {
        "email": "demo@example.test", "id": "fixture-token", "success": True,
    }


@pytest.mark.parametrize("service, domain, external_id, create_path, list_path, detail_path", [
    ("temp-mail", "random.com", "fixture-token", "/mailbox", "/messages", "/messages/msg"),
    ("temp-mail-io", "mail.example", "", "/api/v3/email/new",
     "/api/v3/email/inbox@mail.example/messages", "/api/v3/message/msg"),
    ("HD", "gmail10p.com", "mailbox-id", "/api/email",
     "/api/email/mailbox-id/messages", "/api/email/mailbox-id/messages/msg"),
    ("HD_GMAIL", "gmail.com", "mailbox-id", "/api/g-mail",
     "/api/email/mailbox-id/messages", "/api/email/mailbox-id/messages/msg"),
])
def test_instant_mail_acquires_lists_and_reads_each_backend(
    monkeypatch, service, domain, external_id, create_path, list_path, detail_path,
):
    mailbox = InstantMailMailbox(domain=f"{service}::{domain}", app_key="fixture-key")
    email = f"inbox@{domain}"
    calls = []
    hd = service in ("HD", "HD_GMAIL")

    def request(method, url, **kwargs):
        parsed = urlsplit(url)
        path = parsed.path
        calls.append(path)
        headers = kwargs["headers"]
        if path == "/api/v4/domains":
            assert method == "GET"
            return upstream({"domains": [{"name": domain}]})
        if path == create_path:
            assert method == "POST"
            if hd:
                assert headers["content-type"] == "application/x-www-form-urlencoded"
                assert isinstance(kwargs["data"], bytes)
                assert kwargs["json"] is None
                plain = mailbox._decode_str(kwargs["data"].decode())
                assert plain["email"].endswith(f"@{domain}")
                return upstream({"data": mailbox._encode_str({"email": email, "id": external_id}), "type": "object"})
            if service == "temp-mail":
                assert headers["authorization"] == ""
                return upstream({"mailbox": email, "token": external_id})
            assert kwargs["json"]["domain"] == domain
            return upstream({"email": email, "token": "unused-fixture-token"})

        assert method == "GET"
        if hd:
            assert mailbox._decode_str(unquote(parsed.query)) == {"email": email}
            assert headers["x-app-key"] == "fixture-key"
            assert headers["connection"] == "close"
        elif service == "temp-mail":
            assert headers["authorization"] == external_id
        else:
            assert headers["application-name"] == "web"
            assert "authorization" not in headers
        if path == list_path:
            return upstream({"messages": [
                {"messageId": "msg", "subject": "Hello", "fromText": "sender@example.test",
                 "created_at": "2026-12-31T10:00:00Z", "bodyPreview": "Preview"},
                {"id": "older"},
            ]})
        if path == detail_path:
            return upstream({"id": "msg", "to": email, "body_text": "Plain text", "body_html": "<p>HTML</p>"})
        assert path == detail_path.removesuffix("/msg") + "/missing"
        return upstream({"error": "missing"}, status=404)

    monkeypatch.setattr(requests, "request", request)
    account = mailbox.acquire_mailbox()
    assert account == MailboxAccount(email, external_id, extra={"metadata": {"service": service, "domain": domain}})

    calls.clear()
    page = mailbox.list_messages(account, limit=1)
    assert page.items == [MailboxMessageSummary(
        "msg", subject="Hello", sender="sender@example.test", received_at="2026-12-31T10:00:00+00:00", preview="Preview",
    )]
    assert (page.has_more, page.next_cursor, page.is_complete) == (True, "1", True)
    assert calls == [list_path]
    last = mailbox.list_messages(account, limit=1, cursor=page.next_cursor)
    assert [message.id for message in last.items] == ["older"]
    assert (last.has_more, last.next_cursor) == (False, None)
    assert mailbox.get_current_ids(account) == {"msg", "older"}
    assert calls == [list_path] * 3

    detail = mailbox.get_message(account, "msg")
    assert calls[-1] == detail_path
    assert (detail.id, detail.to, detail.body_text, detail.body_html, detail.metadata) == (
        "msg", email, "Plain text", "<p>HTML</p>", {},
    )
    with pytest.raises(MailboxMessageNotFoundError, match="missing"):
        mailbox.get_message(account, "missing")


def test_instant_mail_provider_is_registered():
    assert get_provider_class("mailbox", "instant_mail_api") is InstantMailMailbox


@pytest.mark.parametrize("email, external_id, metadata, base_url, path, auth_header", [
    ("user@oletters.com", "hd-id", {}, "https://mail-server.1timetech.com/api", "/email/hd-id/messages", "x-app-key"),
    ("user@gmail.com", "gmail-id", {}, "https://mail-server-2.1timetech.com/api", "/email/gmail-id/messages", "x-app-key"),
    ("user@other.example", "", {}, "https://api.internal.temp-mail.io/api", "/v3/email/user@other.example/messages", "application-name"),
    ("user@mobile.example", "fixture-token", {}, "https://mob2.temp-mail.org", "/messages", "authorization"),
    ("user@oletters.com", "fixture-token", {"service": "temp-mail", "domain": "oletters.com"},
     "https://mob2.temp-mail.org", "/messages", "authorization"),
    ("", "gmail-id", {"domain": "gmail.com"},
     "https://mail-server-2.1timetech.com/api", "/email/gmail-id/messages", "x-app-key"),
])
def test_instant_mail_routes_restored_reads(monkeypatch, email, external_id, metadata, base_url, path, auth_header):
    def request(method, url, **kwargs):
        assert method == "GET"
        assert url.split("?")[0] == base_url + path
        assert auth_header in kwargs["headers"]
        return upstream([])

    monkeypatch.setattr(requests, "request", request)
    mailbox = InstantMailMailbox(app_key="fixture-key")
    assert mailbox.list_messages(MailboxAccount(email, external_id, {"metadata": metadata})).items == []


def test_instant_mail_routes_detail_by_saved_service_and_url(monkeypatch):
    token = "sample-access-handle"

    def request(method, url, **kwargs):
        if method == "POST":
            assert url == "https://fixture.example/mailbox"
            return upstream({"mailbox": "user@oletters.com", "token": token})
        assert method == "GET"
        assert url == "https://fixture.example/messages/msg"
        assert kwargs["headers"]["authorization"] == token
        return upstream({"id": "msg"})

    monkeypatch.setattr(requests, "request", request)
    creator = InstantMailMailbox(domain="temp-mail::random.com")
    creator.api = "https://fixture.example"
    account = creator.acquire_mailbox()
    assert account == MailboxAccount("user@oletters.com", token, {
        "metadata": {"service": "temp-mail", "domain": "oletters.com", "api_url": "https://fixture.example"},
    })
    assert InstantMailMailbox().get_message(account, "msg").id == "msg"


@pytest.mark.parametrize("payload, status", [
    ({"messages": []}, 503),
    ({"code": 101, "messages": []}, 200),
    ({"success": False, "messages": []}, 200),
])
def test_instant_mail_propagates_upstream_read_errors(monkeypatch, payload, status):
    monkeypatch.setattr(requests, "request", lambda *_args, **_kwargs: upstream(payload, status))
    mailbox = InstantMailMailbox()
    account = MailboxAccount("user@other.example")
    with pytest.raises(RuntimeError):
        mailbox.list_messages(account)
    with pytest.raises(RuntimeError):
        mailbox.get_message(account, "msg")


def test_instant_mail_waits_using_keywords_present_only_in_detail(monkeypatch):
    calls = []

    def request(method, url, **kwargs):
        calls.append(urlsplit(url).path)
        if url.endswith("/messages"):
            return upstream([{"id": "old"}, {"id": "msg", "subject": "Greetings"}])
        assert url.endswith("/v3/message/msg")
        return upstream({
            "id": "msg", "body_text": "Test Product code 123456",
            "body_html": '<a href="https://example.test/verify">Test Product verification</a>',
        })

    monkeypatch.setattr(requests, "request", request)
    mailbox = InstantMailMailbox()
    account = MailboxAccount("user@other.example")
    assert mailbox.wait_for_code(account, keyword="TEST PRODUCT", before_ids={"old"}, timeout=1) == "123456"
    assert mailbox.wait_for_link(account, keyword="TEST PRODUCT", before_ids={"old"}, timeout=1) == "https://example.test/verify"
    assert calls == ["/api/v3/email/user@other.example/messages", "/api/v3/message/msg"] * 2


def test_instant_mail_domains_endpoint_reads_dynamic_domains(client, monkeypatch):
    calls = []

    def fake_get(url, **kwargs):
        calls.append(url)
        return upstream({"domains": [{"name": "first.example"}, {"name": "second.example"}]})

    monkeypatch.setattr(requests, "get", fake_get)
    response = client.get("/api/providers/mailbox/instant-mail/domains")
    assert response.status_code == 200
    values = {item["value"] for item in response.json()}
    assert values >= {"temp-mail-io::first.example", "temp-mail-io::second.example"}
    assert values >= {"temp-mail::random.com", "HD_GMAIL::gmail.com"}
    assert calls[0].endswith("/v4/domains")


def test_instant_mail_list_domain_options_keeps_static_then_dynamic_order(monkeypatch):
    monkeypatch.setattr(
        requests, "get", lambda *_args, **_kwargs: upstream({"domains": [{"name": "dynamic.example"}]}),
    )
    options = InstantMailMailbox.list_domain_options()
    assert options[0] == {"value": "temp-mail::random.com", "label": "random.com（temp-mail）"}
    assert options[-1] == {"value": "temp-mail-io::dynamic.example", "label": "dynamic.example（temp-mail.io）"}


def test_instant_mail_domains_endpoint_maps_upstream_errors_to_502(client, monkeypatch):
    def fail(*_args, **_kwargs):
        raise RuntimeError("upstream unavailable")

    monkeypatch.setattr(InstantMailMailbox, "list_domain_options", classmethod(fail))
    response = client.get("/api/providers/mailbox/instant-mail/domains")
    assert response.status_code == 502
    assert "upstream unavailable" in response.json()["detail"]
