import json
from email.message import EmailMessage
from unittest.mock import Mock, call
from urllib.parse import parse_qs

import pytest
from requests import HTTPError, Response
from requests.cookies import RequestsCookieJar

from providers.mailbox.base import (
    MailboxAccount, MailboxMessageNotFoundError, MailboxMessageSummary,
)
from providers.mailbox.ddg_email import DDGEmailMailbox
from providers.mailbox.generic_http import GenericHttpMailbox
from providers.mailbox.laoudo import LaoudoMailbox
from providers.mailbox.moemail import MoeMailMailbox


def response(data, status=200):
    result = Response()
    result.status_code = status
    result.url = "https://mail.example.test"
    result._content = json.dumps(data).encode()
    return result


def test_laoudo_reads_with_config_auth_and_mailbox_external_id(monkeypatch):
    mailbox = LaoudoMailbox.from_config({
        "laoudo_auth": "config-token", "laoudo_email": "fixed@example.test", "laoudo_account_id": "fixed-id",
    })
    assert mailbox.acquire_mailbox() == MailboxAccount("fixed@example.test", "fixed-id")
    account = MailboxAccount("", "bound-id", {"auth": {"session_token": "ignored-token"}})
    get = Mock(return_value=response({"data": {"list": [
        {"emailId": 1, "subject": "Hello", "from": "sender@example.test", "content": "text", "html": "<p>html</p>"},
        {"id": 2},
    ]}}))
    monkeypatch.setattr("curl_cffi.requests.get", get)

    page = mailbox.list_messages(account, limit=1)
    assert page.items == [MailboxMessageSummary("1", "Hello", "sender@example.test")]
    assert page.has_more
    assert [item.id for item in mailbox.list_messages(account, limit=1, cursor=page.next_cursor).items] == ["2"]
    detail = mailbox.get_message(account, "1")
    assert (detail.body_text, detail.body_html) == ("text", "<p>html</p>")
    assert get.call_args.kwargs["params"]["accountId"] == "bound-id"
    assert get.call_args.kwargs["headers"]["authorization"] == "config-token"
    with pytest.raises(MailboxMessageNotFoundError):
        mailbox.get_message(account, "missing")
    get.return_value = response({}, 502)
    with pytest.raises(HTTPError, match="502"):
        mailbox.list_messages(account)


@pytest.fixture
def moe_upstream(monkeypatch):
    upstream = Mock()
    upstream.register = Mock(return_value=response({}))
    upstream.login = Mock()
    upstream.generate = Mock(return_value=response({"id": "box-1", "email": "box@example.test"}))
    upstream.read = Mock(return_value=response({"messages": [
        {"id": "mail-1", "subject": "Welcome", "body_text": "original text",
         "body_html": "<p>original html</p>", "verification_code": "654321"},
    ]}))

    class Session:
        def __init__(self):
            self.cookies = RequestsCookieJar()

        def get(self, url, **kwargs):
            if url.endswith("/api/auth/csrf"):
                return response({"csrfToken": "mock-csrf"})
            if url.endswith("/api/config"):
                return response({"emailDomains": "example.test"})
            assert url.endswith("/api/emails/box-1")
            token = next((cookie.value for cookie in self.cookies if "session-token" in cookie.name), None)
            return upstream.read(token)

        def post(self, url, **kwargs):
            if url.endswith("/api/auth/register"):
                return upstream.register(**kwargs["json"])
            if url.endswith("/api/emails/generate"):
                return upstream.generate(**kwargs["json"])
            assert url.endswith("/api/auth/callback/credentials")
            form = parse_qs(kwargs["data"])
            status, token = upstream.login(form["username"][0], form["password"][0])
            if token:
                self.cookies.set("authjs.session-token", token)
            return response({}, status)

    monkeypatch.setattr(MoeMailMailbox, "_new_session", lambda self: Session())
    return upstream


def test_moemail_direct_read_logs_in_and_persists_token(moe_upstream):
    moe_upstream.login.return_value = (200, "configured-login-token")
    mailbox = MoeMailMailbox("https://mail.example.test", username="configured-user", password="configured-pass")
    mailbox._register_and_login = Mock(side_effect=AssertionError("read attempted registration"))
    account = MailboxAccount(email="", external_id="box-1")
    assert mailbox._session is None

    assert mailbox.list_messages(account).items == [MailboxMessageSummary("mail-1", "Welcome")]
    assert account == MailboxAccount("", "box-1", {"auth": {"session_token": "configured-login-token"}})
    detail = mailbox.get_message(account, "mail-1")
    assert (detail.body_text, detail.body_html) == ("original text", "<p>original html</p>")
    assert detail.metadata == {"verification_code": "654321"}
    with pytest.raises(MailboxMessageNotFoundError):
        mailbox.get_message(account, "missing")
    moe_upstream.login.assert_called_once_with("configured-user", "configured-pass")
    moe_upstream.read.assert_has_calls([call("configured-login-token")] * 3)
    moe_upstream.read.return_value = response({}, 503)
    with pytest.raises(HTTPError, match="503"):
        mailbox.list_messages(account)
    mailbox._register_and_login.assert_not_called()
    moe_upstream.generate.assert_not_called()


@pytest.mark.parametrize("status", [401, 403])
def test_moemail_cold_restore_and_refresh_uses_original_auto_account(moe_upstream, status):
    moe_upstream.login.side_effect = [(200, "original-token"), (200, "refreshed-token")]
    mailbox = MoeMailMailbox("https://mail.example.test")
    account = mailbox.acquire_mailbox()
    del mailbox
    credentials = moe_upstream.register.call_args.kwargs
    assert account == MailboxAccount("box@example.test", "box-1", {"auth": {
        "username": credentials["username"], "password": credentials["password"], "session_token": "original-token",
    }})
    account = MailboxAccount(account.email, account.external_id, json.loads(json.dumps(account.extra)))
    restored = MoeMailMailbox("https://mail.example.test")
    restored._register_and_login = Mock(side_effect=AssertionError("read attempted registration"))
    assert restored._session is None
    assert restored.get_message(account, "mail-1").id == "mail-1"
    assert moe_upstream.login.call_count == 1
    moe_upstream.read.side_effect = [response({}, status), moe_upstream.read.return_value]

    assert restored.list_messages(account).items[0].id == "mail-1"
    assert account.external_id == "box-1"
    assert account.extra["auth"]["session_token"] == "refreshed-token"
    assert moe_upstream.login.call_args_list == [call(credentials["username"], credentials["password"])] * 2
    assert moe_upstream.read.call_args_list == [call("original-token"), call("original-token"), call("refreshed-token")]
    restored._register_and_login.assert_not_called()
    assert moe_upstream.generate.call_count == 1


def test_moemail_bind_initializes_auth_without_reading_and_retries_only_once(moe_upstream):
    mailbox = MoeMailMailbox("https://mail.example.test", "config-user", "config-pass", "config-token")
    account = MailboxAccount("", "box-1")
    mailbox.ensure_read_session(account)
    assert account.extra == {"auth": {"session_token": "config-token"}}
    moe_upstream.login.assert_not_called()
    moe_upstream.read.assert_not_called()
    moe_upstream.login.return_value = (200, "refresh-token")
    moe_upstream.read.return_value = response({}, 401)

    with pytest.raises(HTTPError, match="401"):
        mailbox.get_message(account, "mail-1")
    assert account.extra == {"auth": {"session_token": "refresh-token"}}
    moe_upstream.login.assert_called_once_with("config-user", "config-pass")
    assert moe_upstream.read.call_args_list == [call("config-token"), call("refresh-token")]
    moe_upstream.register.assert_not_called()
    moe_upstream.generate.assert_not_called()


def test_moemail_uses_saved_credentials_before_config_token(moe_upstream):
    mailbox = MoeMailMailbox("https://mail.example.test", session_token="unrelated-token")
    account = MailboxAccount("", "box-1", {"auth": {"username": "saved-user", "password": "saved-pass"}})
    moe_upstream.login.return_value = (200, "saved-login-token")
    assert mailbox.list_messages(account).items[0].id == "mail-1"
    moe_upstream.login.assert_called_once_with("saved-user", "saved-pass")
    moe_upstream.read.assert_called_once_with("saved-login-token")
    assert account.extra["auth"]["session_token"] == "saved-login-token"


@pytest.mark.parametrize("auth", [{}, {"session_token": "expired-token"}])
def test_moemail_read_fails_without_usable_credentials(moe_upstream, auth):
    mailbox = MoeMailMailbox("https://mail.example.test")
    mailbox._register_and_login = Mock(side_effect=AssertionError("read attempted registration"))
    account = MailboxAccount("", "box-1", {"auth": auth} if auth else {})
    moe_upstream.read.return_value = response({}, 401)
    if auth:
        with pytest.raises(HTTPError, match="401"):
            mailbox.list_messages(account)
        moe_upstream.read.assert_called_once_with("expired-token")
    else:
        with pytest.raises(RuntimeError, match="authentication"):
            mailbox.list_messages(account)
        moe_upstream.read.assert_not_called()
    mailbox._register_and_login.assert_not_called()
    moe_upstream.login.assert_not_called()
    moe_upstream.generate.assert_not_called()


def test_moemail_failed_relogin_keeps_original_auth_and_does_not_retry_read(moe_upstream):
    mailbox = MoeMailMailbox("https://mail.example.test")
    account = MailboxAccount("", "box-1", {"auth": {
        "session_token": "expired-token", "username": "saved-user", "password": "saved-pass",
    }})
    moe_upstream.read.return_value = response({}, 401)
    moe_upstream.login.return_value = (403, None)
    with pytest.raises(HTTPError, match="403"):
        mailbox.list_messages(account)
    assert account.extra["auth"]["session_token"] == "expired-token"
    moe_upstream.login.assert_called_once_with("saved-user", "saved-pass")
    moe_upstream.read.assert_called_once_with("expired-token")
    moe_upstream.register.assert_not_called()
    moe_upstream.generate.assert_not_called()


def test_ddg_imap_lists_headers_and_reads_only_matching_recipients(monkeypatch):
    post = Mock(return_value=response({"address": "alias"}))
    monkeypatch.setattr("requests.post", post)
    mailbox = DDGEmailMailbox(bearer="alias-token", imap_host="imap.example.test",
                             imap_user="forward@example.test", imap_pass="imap-password")
    account = mailbox.acquire_mailbox()
    assert account == MailboxAccount("alias@duck.com", "alias")
    assert post.call_args.kwargs["headers"]["authorization"] == "Bearer alias-token"

    def message(to):
        msg = EmailMessage()
        msg["To"] = to
        msg["From"] = "noreply@example.test"
        msg["Subject"] = "Welcome"
        msg["Date"] = "Thu, 31 Dec 2026 10:30:00 +0000"
        msg.set_content("plain text")
        msg.add_alternative("<p>HTML</p>", subtype="html")
        return msg.as_bytes()

    mails = {"1": message("alias@duck.com"), "2": message("Alias <ALIAS@duck.com>"),
             "3": message("another-alias@duck.com")}

    def uid(command, *args):
        if command == "SEARCH":
            return "OK", [b"1 2 3"]
        key, section = args
        if key not in mails:
            return "OK", [None]
        payload = mails[key].split(b"\n\n", 1)[0] + b"\n\n" if "HEADER.FIELDS" in section else mails[key]
        return "OK", [(b"message", payload)]

    imap = Mock()
    imap.__enter__ = Mock(return_value=imap)
    imap.__exit__ = Mock(return_value=False)
    imap.select.return_value = ("OK", [b"3"])
    imap.uid.side_effect = uid
    connect = Mock(return_value=imap)
    monkeypatch.setattr("imaplib.IMAP4_SSL", connect)

    page = mailbox.list_messages(account, limit=1)
    assert page.items == [MailboxMessageSummary("2", "Welcome", "noreply@example.test", "2026-12-31T10:30:00+00:00")]
    assert page.has_more and page.next_cursor == "2"
    assert [item.id for item in mailbox.list_messages(account, cursor=page.next_cursor).items] == ["1"]
    assert mailbox.get_current_ids(account) == {"1", "2"}
    assert all("HEADER.FIELDS" in c.args[2] for c in imap.uid.call_args_list if c.args[0] == "FETCH")
    detail = mailbox.get_message(account, "2")
    assert (detail.to, detail.body_text, detail.body_html) == ("Alias <ALIAS@duck.com>", "plain text\n", "<p>HTML</p>\n")
    for key in ("3", "4", "1:3"):
        with pytest.raises(MailboxMessageNotFoundError):
            mailbox.get_message(account, key)
    imap.login.assert_called_with("forward@example.test", "imap-password")
    imap.uid.side_effect = None
    imap.uid.return_value = ("NO", [b"search failed"])
    with pytest.raises(RuntimeError, match="SEARCH failed"):
        mailbox.list_messages(account)
    with pytest.raises(RuntimeError, match="requires IMAP"):
        DDGEmailMailbox().list_messages(account)


@pytest.mark.parametrize("use_detail", [False, True])
def test_generic_http_restores_pipeline_context_and_separates_summary_from_body(monkeypatch, use_detail):
    base = "https://mail.example.test"
    pipeline = {
        "email_mode": "generate",
        "create_email": {"method": "POST", "path": "/create",
                         "extract": {"email": "address", "external_id": "id", "route": "route"}},
        "list_emails": {"path": "/{route}/{external_id}", "params": {"email": "{email}"}},
        "response_list_path": "messages", "response_id_field": "message_key",
    }
    if use_detail:
        pipeline["get_detail"] = {"path": "/{route}/{external_id}/{message_id}"}
    settings = {"api_url": base, "auth_type": "bearer", "auth_token": "static-token"}
    message = {"message_key": "mail-1", "subject": "Welcome", "body_text": "text",
               "body_html": "<p>HTML</p>", "verification_code": "654321"}

    def request(session, method, url, **kwargs):
        assert session.headers["authorization"] == "Bearer static-token"
        if url == f"{base}/create":
            assert method == "POST"
            return response({"address": "created@example.test", "id": "box-1", "route": "inbox"})
        if url == f"{base}/inbox/box-1":
            assert kwargs["params"] == {"email": "created@example.test"}
            return response({"messages": [message, {"message_key": "mail-2"}]})
        if url == f"{base}/inbox/box-1/mail-1":
            assert use_detail
            return response(message)
        if url == f"{base}/other-route/box-2":
            assert kwargs["params"] == {"email": "other@example.test"}
            return response({"messages": []})
        assert url == f"{base}/inbox/box-1/missing" and use_detail
        return response({}, 404)

    mocked_request = Mock(side_effect=request)
    monkeypatch.setattr("requests.Session.request", lambda session, *args, **kwargs: mocked_request(session, *args, **kwargs))
    account = GenericHttpMailbox(pipeline, settings).acquire_mailbox()
    assert account == MailboxAccount("created@example.test", "box-1", {"metadata": {"route": "inbox"}})
    restored = GenericHttpMailbox(pipeline, settings)
    page = restored.list_messages(account, limit=1)
    assert page.items == [MailboxMessageSummary("mail-1", "Welcome")]
    assert mocked_request.call_count == 2
    assert page.has_more
    assert [item.id for item in restored.list_messages(account, limit=1, cursor=page.next_cursor).items] == ["mail-2"]
    detail = restored.get_message(account, "mail-1")
    assert (detail.body_text, detail.body_html) == ("text", "<p>HTML</p>")
    assert detail.metadata == {"verification_code": "654321"}
    with pytest.raises(MailboxMessageNotFoundError):
        restored.get_message(account, "missing")
    other = MailboxAccount("other@example.test", "box-2", {"metadata": {"route": "other-route"}})
    assert restored.list_messages(other).items == []
    assert restored.list_messages(account).items[0].id == "mail-1"
    mocked_request.side_effect = [response({}, 502), response({"unexpected": []})]
    with pytest.raises(HTTPError, match="502"):
        restored.list_messages(account)
    with pytest.raises(RuntimeError, match="must contain a message list"):
        restored.list_messages(account)
