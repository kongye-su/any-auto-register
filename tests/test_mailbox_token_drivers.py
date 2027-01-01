import json
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit

import pytest
import requests

from providers.mailbox import testmail
from providers.mailbox.base import MailboxAccount, MailboxMessageNotFoundError, MailboxMessageSummary
from providers.mailbox.duckmail import DuckMailMailbox
from providers.mailbox.tempmail_lol import TempMailLolMailbox
from providers.mailbox.tempmail_web import TempMailWebMailbox


def upstream(payload, status=200):
    response = requests.Response()
    response.status_code = status
    response._content = json.dumps(payload).encode()
    return response


@pytest.mark.parametrize("driver", ["lol", "web"])
def test_tempmail_embedded_details_and_base_polling(monkeypatch, driver):
    email = "receiver@example.test"
    token = "fixture-token"
    calls = []
    message = {
        "id": "msg", "from": "sender@example.test", "to": email, "subject": "Welcome",
        "date": 1_735_689_600_000, "createdAt": "2025-01-01T00:00:00Z",
        "body": "Test Product code 456789",
        "html": '<a href="https://example.test/verify">Verification</a>',
    }
    state = {"messages": [message, {"id": "older"}], "status": 200}

    if driver == "lol":
        mailbox = TempMailLolMailbox()
        create_path, list_path = "/v2/inbox/create", "/v2/inbox"

        def post(url, **kwargs):
            calls.append(urlsplit(url).path)
            assert kwargs["json"] == {}
            return upstream({"address": email, "token": token})

        def get(url, **kwargs):
            calls.append(urlsplit(url).path)
            assert kwargs["params"] == {"token": token}
            return upstream({"emails": state["messages"]}, state["status"])

        monkeypatch.setattr(requests, "post", post)
        monkeypatch.setattr(requests, "get", get)
        error = requests.HTTPError
    else:
        mailbox = TempMailWebMailbox()
        create_path, list_path = "/mailbox", "/messages"

        def evaluate(_script, args):
            calls.append(urlsplit(args["targetUrl"]).path)
            if args["method"] == "POST":
                assert args["authHeader"] == ""
                return {"status": 200, "body": json.dumps({"mailbox": email, "token": token})}
            assert args["authHeader"] == f"Bearer {token}"
            return {"status": state["status"], "body": json.dumps({"messages": state["messages"]})}

        monkeypatch.setattr(mailbox, "_ensure_browser", lambda: SimpleNamespace(evaluate=evaluate))
        monkeypatch.setattr(mailbox, "_run_in_browser_thread", lambda fn: fn())
        error = RuntimeError

    assert mailbox.acquire_mailbox() == MailboxAccount(email, token)
    restored = MailboxAccount(email, token)
    page = mailbox.list_messages(restored, limit=1)
    assert page.items == [MailboxMessageSummary(
        "msg", "Welcome", "sender@example.test", "2025-01-01T00:00:00+00:00", "Test Product code 456789",
    )]
    assert (page.has_more, page.next_cursor, page.is_complete) == (True, "1", True)
    assert calls == [create_path, list_path]

    last = mailbox.list_messages(restored, cursor=page.next_cursor)
    assert last.items == [MailboxMessageSummary("older")]
    assert (last.has_more, last.next_cursor) == (False, None)
    assert mailbox.get_current_ids(restored) == {"msg", "older"}

    detail = mailbox.get_message(restored, "msg")
    assert (detail.to, detail.body_text, detail.body_html, detail.metadata) == (email, message["body"], message["html"], {})
    assert mailbox.wait_for_code(restored, keyword="TEST PRODUCT", before_ids={"older"}, timeout=1) == "456789"
    assert mailbox.wait_for_link(restored, keyword="verification", before_ids={"older"}, timeout=1) == "https://example.test/verify"
    with pytest.raises(MailboxMessageNotFoundError, match="missing"):
        mailbox.get_message(restored, "missing")

    state["messages"] = []
    assert mailbox.list_messages(restored).items == []
    state["status"] = 429
    calls.clear()
    with pytest.raises(error, match="429"):
        mailbox.list_messages(restored)
    assert calls == [list_path]
    with pytest.raises(error, match="429"):
        mailbox.get_message(restored, "msg")
    assert calls == [list_path, list_path]


def test_tempmail_lol_expired_mailbox_is_an_access_error(monkeypatch):
    monkeypatch.setattr(requests, "get", lambda *args, **kwargs: upstream({"expired": True, "emails": []}))
    with pytest.raises(RuntimeError, match="过期"):
        TempMailLolMailbox().list_messages(MailboxAccount("receiver@example.test", "fixture-token"))


def test_duckmail_acquires_pages_and_reads_details(monkeypatch):
    provider_url = "https://api.example.test"
    email = "canonical@example.test"
    token = "fixture-token"
    mailbox = DuckMailMailbox("https://proxy.example.test", provider_url, "fixture-static-bearer")
    calls = []
    submitted = []
    state = {"status": 200, "empty": False}

    def endpoint(url):
        parsed = urlsplit(url)
        assert (parsed.netloc, parsed.path) == ("proxy.example.test", "/api/mail")
        value = parse_qs(parsed.query)["endpoint"][0]
        calls.append(value)
        return value

    def post(url, **kwargs):
        path = endpoint(url)
        assert kwargs["headers"]["authorization"] == "Bearer fixture-static-bearer"
        assert kwargs["headers"]["x-api-provider-base-url"] == provider_url
        submitted.append(kwargs["json"])
        if path == "/accounts":
            assert kwargs["json"]["address"].endswith("@example.test")
            return upstream({"address": email}, 201)
        assert path == "/token"
        return upstream({"token": token})

    def get(url, **kwargs):
        path = endpoint(url)
        assert kwargs["headers"] == {"authorization": f"Bearer {token}", "x-api-provider-base-url": provider_url}
        if state["status"] != 200:
            return upstream({"error": "unavailable"}, state["status"])
        if path == "/messages?page=1":
            if state["empty"]:
                return upstream({"hydra:member": []})
            return upstream({
                "hydra:member": [
                    {"id": "msg", "subject": "Hello", "from": {"address": "sender@example.test"},
                     "createdAt": "2025-01-01T00:00:00Z", "intro": "Preview"},
                    {"id": "older"},
                ],
                "hydra:totalItems": 3,
                "hydra:view": {"hydra:next": "/messages?page=2"},
            })
        if path == "/messages?page=2":
            return upstream({"hydra:member": [{"id": "oldest"}], "hydra:totalItems": 3})
        if path == "/messages/msg":
            return upstream({"id": "msg", "to": [{"address": email}], "text": "Plain text", "html": ["<p>HTML</p>"]})
        assert path == "/messages/missing"
        return upstream({"error": "missing"}, 404)

    monkeypatch.setattr(requests, "post", post)
    monkeypatch.setattr(requests, "get", get)
    account = mailbox.acquire_mailbox()
    assert account == MailboxAccount(email, token, {"auth": {"username": email, "password": submitted[0]["password"]}})
    assert submitted[1] == {"address": email, "password": submitted[0]["password"]}
    assert calls == ["/accounts", "/token"]

    restored = MailboxAccount(email, token)
    calls.clear()
    page = mailbox.list_messages(restored, limit=1)
    assert page.items == [MailboxMessageSummary("msg", "Hello", "sender@example.test", "2025-01-01T00:00:00+00:00", "Preview")]
    assert calls == ["/messages?page=1"]
    assert page.is_complete and page.has_more
    second = mailbox.list_messages(restored, limit=1, cursor=page.next_cursor)
    assert [item.id for item in second.items] == ["older"]
    assert second.has_more
    last = mailbox.list_messages(restored, limit=1, cursor=second.next_cursor)
    assert last.items == [MailboxMessageSummary("oldest")]
    assert last.is_complete and not last.has_more and last.next_cursor is None
    assert calls == ["/messages?page=1", "/messages?page=1", "/messages?page=2"]

    detail = mailbox.get_message(restored, "msg")
    assert (detail.id, detail.to, detail.body_text, detail.body_html, detail.metadata) == ("msg", email, "Plain text", "<p>HTML</p>", {})
    assert calls[-1] == "/messages/msg"
    with pytest.raises(MailboxMessageNotFoundError, match="missing"):
        mailbox.get_message(restored, "missing")
    state["empty"] = True
    assert mailbox.list_messages(restored).items == []
    state["status"] = 401
    with pytest.raises(requests.HTTPError, match="401"):
        mailbox.list_messages(restored)
    with pytest.raises(requests.HTTPError, match="401"):
        mailbox.get_message(restored, "msg")


def test_testmail_filters_by_acquisition_timestamp_and_preserves_body(monkeypatch):
    mailbox = testmail.TestmailMailbox(
        api_url="https://inbox.example.test/api/json", api_key="fixture-key",
        namespace="fixture-namespace", tag_prefix="prefix",
    )
    started = 1_735_689_600_000
    monkeypatch.setattr("time.time", lambda: started / 1000)
    account = mailbox.acquire_mailbox()
    assert account.external_id.startswith("prefix.")
    assert account.email == f"fixture-namespace.{account.external_id}@inbox.testmail.app"
    assert account.extra == {"metadata": {"created_at_ms": started}}

    calls = []
    deliveries = [
        {"id": "before-acquisition", "timestamp": started - 1, "tag": account.external_id, "text": "999999"},
        {"id": "msg", "timestamp": started, "tag": account.external_id, "subject": "Welcome",
         "from": "sender@example.test", "to": account.email,
         "text": "Test Product code 456789", "html": "<p>456789</p>"},
        {"id": "same-mailbox", "timestamp": started, "tag": account.external_id, "text": "another message"},
        {"id": "wrong-tag", "timestamp": started, "tag": "other", "text": "111111"},
    ]
    state = {"error": None, "status": 200}

    def get(url, *, params, **kwargs):
        calls.append(params)
        assert url == "https://inbox.example.test/api/json"
        assert params["apikey"] == "fixture-key"
        assert params["namespace"] == "fixture-namespace"
        assert params["tag"] == account.external_id
        assert params["timestamp_from"] == started
        if state["error"] or state["status"] != 200:
            return upstream(state["error"] or {"emails": []}, state["status"])
        found = [mail for mail in deliveries
                 if mail["tag"] == params["tag"] and mail["timestamp"] >= params["timestamp_from"]]
        offset = params.get("offset", 0)
        return upstream({"result": "success", "total": len(found), "emails": found[offset:offset + params["limit"]]})

    monkeypatch.setattr(requests, "get", get)
    restored = MailboxAccount(account.email, account.external_id, account.extra)
    page = mailbox.list_messages(restored, limit=1)
    assert page.items == [MailboxMessageSummary(
        "msg", "Welcome", "sender@example.test", "2025-01-01T00:00:00+00:00", "Test Product code 456789",
    )]
    assert page.has_more and page.is_complete and len(calls) == 1
    next_page = mailbox.list_messages(restored, limit=1, cursor=page.next_cursor)
    assert [item.id for item in next_page.items] == ["same-mailbox"]
    assert not next_page.has_more and next_page.next_cursor is None
    assert mailbox.get_current_ids(restored) == {"msg", "same-mailbox"}

    detail = mailbox.get_message(restored, "msg")
    assert (detail.to, detail.body_text, detail.body_html, detail.metadata) == (
        account.email, "Test Product code 456789", "<p>456789</p>", {},
    )
    assert mailbox.wait_for_code(restored, keyword="TEST PRODUCT", timeout=1) == "456789"
    with pytest.raises(MailboxMessageNotFoundError, match="before-acquisition"):
        mailbox.get_message(restored, "before-acquisition")
    deliveries.clear()
    assert mailbox.list_messages(restored).items == []
    state["error"] = {"result": "fail", "message": "denied", "emails": []}
    with pytest.raises(RuntimeError, match="denied"):
        mailbox.list_messages(restored)
    state.update(error=None, status=503)
    with pytest.raises(requests.HTTPError, match="503"):
        mailbox.list_messages(restored)
    with pytest.raises(requests.HTTPError, match="503"):
        mailbox.get_message(restored, "msg")
