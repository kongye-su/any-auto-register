from types import SimpleNamespace
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread
import json

import pytest

import requests

from api.provider_settings import get_instant_mail_domains
from providers import get_provider_class
from providers.mailbox.instant_mail import InstantMailMailbox
from providers.mailbox.base import MailboxAccount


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


@pytest.mark.parametrize("service, domain, path", [
    ("HD", "gmail10p.com", "/api/email"),
    ("HD_GMAIL", "gmail.com", "/api/g-mail"),
])
def test_hd_posts_raw_cipher_without_triggering_json_body_parser(service, domain, path):
    calls = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            body = self.rfile.read(int(self.headers["Content-Length"]))
            calls.append((self.path, self.headers, body))
            if self.headers.get_content_type() == "application/json":
                self.send_response(400)
                self.end_headers()
                self.wfile.write(b"<!DOCTYPE html><pre>Bad Request</pre>")
                return
            plain = InstantMailMailbox._decode_str(body.decode("utf-8"))
            payload = {"email": plain["email"], "id": "fixture-mailbox-token"}
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps({
                "data": InstantMailMailbox._encode_str(payload), "type": "object",
            }).encode("utf-8"))

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        mailbox = InstantMailMailbox(domain=f"{service}::{domain}", app_key="fixture-app-key")
        mailbox.api = f"http://127.0.0.1:{server.server_port}/api"
        account = mailbox.get_email()
        assert account.email.endswith(f"@{domain}")
        assert account.account_id == "fixture-mailbox-token"
        assert calls[0][0] == path
        assert calls[0][1].get_content_type() == "application/x-www-form-urlencoded"
        assert calls[0][1]["x-app-key"] == "fixture-app-key"
        assert calls[0][1]["Connection"] == "close"
        assert not calls[0][2].startswith(b'"')
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_instant_mail_creates_mailbox_and_reads_messages(monkeypatch):
    calls = []

    def request(method, url, **kwargs):
        calls.append((method, url, kwargs))
        if url.endswith("/v4/domains"):
            payload = {"domains": [{"name": "mail.example"}]}
        elif url.endswith("/v3/email/new"):
            payload = {"email": "abc123@mail.example", "token": "secret-token"}
        else:
            payload = {"messages": [{
                "id": "message-1", "subject": "Your code",
                "body_text": "Verification code 123456",
                "body_html": "<b>123456</b>", "attachments": [],
            }]}
        return SimpleNamespace(ok=True, status_code=200, json=lambda: payload, text="")

    monkeypatch.setattr("requests.request", request)
    mailbox = InstantMailMailbox(domain="temp-mail-io::mail.example")

    account = mailbox.get_email()
    messages = mailbox._fetch_messages(account)

    assert account.email == "abc123@mail.example"
    assert account.account_id == ""
    assert messages[0]["messageId"] == "message-1"
    assert messages[0]["bodyPreview"] == "Verification code 123456"
    assert messages[0]["attachmentsCount"] == 0
    assert mailbox.get_current_ids(account) == {"message-1"}
    assert calls[1][2]["json"]["domain"] == "mail.example"
    assert calls[2][1].endswith("/v3/email/abc123@mail.example/messages")


def test_instant_mail_provider_is_registered():
    assert get_provider_class("mailbox", "instant_mail_api") is InstantMailMailbox


def test_instant_mail_all_service_variants_use_the_documented_protocols(monkeypatch):
    cases = {
        "temp-mail": {"mailbox": "legacy@random.com", "token": "legacy-token", "domain": "random.com"},
        "temp-mail-io": {"email": "io@example.com", "token": "io-token", "domain": "example.com"},
        "HD": {"email": "hd@example.com", "id": "hd-token", "domain": "gmail10p.com"},
        "HD_GMAIL": {"email": "gmail@gmail.com", "id": "gmail-token", "domain": "gmail.com"},
    }

    for service, creation in cases.items():
        mailbox = InstantMailMailbox(domain=f"{service}::{creation['domain']}", app_key="app-key")
        calls = []

        def fake_request(method, path, **kwargs):
            calls.append((method, path, kwargs))
            if path == "v4/domains":
                return {"domains": [{"name": "example.com"}]}
            if method == "POST":
                return creation
            return {"messages": [{"id": f"{service}-message", "text": "123456"}]}

        monkeypatch.setattr(mailbox, "_request_json", fake_request)
        account = mailbox.get_email()
        messages = mailbox._fetch_messages(account)

        assert account.email == creation.get("email") or account.email == creation.get("mailbox")
        expected_token = "" if service == "temp-mail-io" else (creation.get("id") or creation.get("token"))
        assert account.account_id == expected_token
        assert messages[0]["messageId"] == f"{service}-message"
        assert any(call[0] == "POST" for call in calls) or service in ("temp-mail", "HD", "HD_GMAIL")
        assert calls[-1][0] == "GET"

    value = {"email": "demo@example.com", "count": 2}
    encoded = InstantMailMailbox._encode_str(value)
    assert InstantMailMailbox._decode_str(encoded) == value


def test_instant_mail_domain_settings_endpoint_reads_dynamic_domains_directly(monkeypatch):
    calls = []

    def fake_get(url, **kwargs):
        calls.append((url, kwargs))
        return SimpleNamespace(
            ok=True, status_code=200,
            json=lambda: {"domains": [{"name": "first.example"}, {"name": "second.example"}]},
        )

    monkeypatch.setattr(requests, "get", fake_get)

    dynamic = get_instant_mail_domains()

    assert {item["value"] for item in dynamic} >= {"temp-mail-io::first.example", "temp-mail-io::second.example"}
    assert {item["value"] for item in dynamic} >= {"temp-mail::random.com", "HD_GMAIL::gmail.com"}
    assert calls[0][0].endswith("/v4/domains")


def test_instant_mail_list_domain_options_keeps_static_then_dynamic_order(monkeypatch):
    monkeypatch.setattr(
        requests, "get",
        lambda *_args, **_kwargs: SimpleNamespace(
            ok=True, status_code=200,
            json=lambda: {"domains": [{"name": "dynamic.example"}]},
        ),
    )

    options = InstantMailMailbox.list_domain_options()

    assert options[0] == {"value": "temp-mail::random.com", "label": "random.com（temp-mail）"}
    assert options[-1] == {"value": "temp-mail-io::dynamic.example", "label": "dynamic.example（temp-mail.io）"}


def test_instant_mail_wait_for_code_keyword_matches_full_detail(monkeypatch):
    mailbox = InstantMailMailbox()
    monkeypatch.setattr(mailbox, "_fetch_messages", lambda _account: [{"id": "message-1", "subject": "Verification", "bodyPreview": ""}])
    monkeypatch.setattr(mailbox, "_fetch_detail", lambda _account, _message_id: {"id": "message-1", "subject": "Verification", "bodyPreview": "OpenAI code 123456"})

    assert mailbox.wait_for_code(MailboxAccount("user@example.test"), keyword="openai", timeout=1) == "123456"


def test_instant_mail_domains_endpoint_maps_upstream_errors_to_502(monkeypatch):
    from fastapi import HTTPException

    def fail(*_args, **_kwargs):
        raise RuntimeError("upstream unavailable")

    monkeypatch.setattr(InstantMailMailbox, "list_domain_options", classmethod(fail))

    with pytest.raises(HTTPException) as error:
        get_instant_mail_domains()

    assert error.value.status_code == 502


def test_instant_mail_routes_reads_by_account_metadata_or_domain(monkeypatch):
    # Configured as temp-mail-io globally, yet reading HD / HD_GMAIL / temp-mail accounts routes accurately.
    mailbox = InstantMailMailbox(domain="temp-mail-io::example.com", app_key="app-key")
    calls = []

    def fake_request(method, url, **kwargs):
        calls.append((method, url, kwargs))
        return SimpleNamespace(ok=True, status_code=200, json=lambda: [], text="")

    monkeypatch.setattr("requests.request", fake_request)

    # 1. HD domain (oletters.com) routes to HD mail-server even when configured as temp-mail-io.
    mailbox._fetch_messages(MailboxAccount(email="user@oletters.com", account_id="hd-id-1"))
    assert calls[-1][1].startswith("https://mail-server.1timetech.com/api/email/hd-id-1/messages?")
    assert calls[-1][2]["headers"]["x-app-key"] == "app-key"

    # 2. HD_GMAIL domain (gmail.com) routes to mail-server-2.
    mailbox._fetch_messages(MailboxAccount(email="user@gmail.com", account_id="gmail-id-1"))
    assert calls[-1][1].startswith("https://mail-server-2.1timetech.com/api/email/gmail-id-1/messages?")

    # 3. Non-HD domain without account_id routes to temp-mail-io (even from an HD_GMAIL instance).
    hd_mailbox = InstantMailMailbox(domain="HD_GMAIL::gmail.com", app_key="app-key")
    hd_mailbox._fetch_messages(MailboxAccount(email="user@other.example", account_id=""))
    assert calls[-1][1] == "https://api.internal.temp-mail.io/api/v3/email/user@other.example/messages"

    # 4. Non-HD domain with account_id routes to temp-mail (Bearer token).
    hd_mailbox._fetch_messages(MailboxAccount(email="user@mob.example", account_id="jwt-token"))
    assert calls[-1][1] == "https://mob2.temp-mail.org/messages"
    assert calls[-1][2]["headers"]["authorization"] == "jwt-token"

    # 5. Saved extra metadata.service takes precedence over domain inference.
    hd_mailbox._fetch_detail(
        MailboxAccount(
            email="user@oletters.com",
            account_id="saved-token",
            extra={"provider_resource": {"metadata": {"service": "temp-mail", "api_url": "https://mob2.temp-mail.org"}}},
        ),
        "msg-9",
    )
    assert calls[-1][1] == "https://mob2.temp-mail.org/messages/msg-9"
    assert calls[-1][2]["headers"]["authorization"] == "saved-token"
