"""outlookEmail mailbox provider tests."""
from __future__ import annotations

import inspect
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from app.providers.provider_factory import create_mailbox
from providers.mailbox.outlook_email import OutlookEmailMailbox
from providers.mailbox.base import (
    BaseMailbox, FallbackMailbox, MailboxAccount, MailboxMessageDetail,
    MailboxMessageNotFoundError, MailboxMessagePage, MailboxMessageSummary,
)
from providers.mailbox.laoudo import LaoudoMailbox
from db.provider_definitions_repository import ProviderDefinitionsRepository


class FakeResponse:
    def __init__(self, payload, *, status_code: int = 200):
        self.payload = payload
        self.status_code = status_code

    def json(self):
        return self.payload

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")


class FakeSession:
    def __init__(self, responses):
        self.responses = list(responses)
        self.headers = {}
        self.cookies = {}
        self.proxies = {}
        self.verify = True
        self.calls = []

    def get(self, url, **kwargs):
        self.calls.append({"url": url, "kwargs": kwargs, "headers": dict(self.headers)})
        if not self.responses:
            raise AssertionError(f"unexpected request: {url}")
        return self.responses.pop(0)

    def post(self, url, **kwargs):
        self.calls.append({"url": url, "kwargs": kwargs, "headers": dict(self.headers), "method": "POST"})
        if not self.responses:
            raise AssertionError(f"unexpected request: {url}")
        return self.responses.pop(0)


def test_outlook_email_fixed_email_does_not_expose_provider_secrets():
    mailbox = OutlookEmailMailbox(
        api_url="mail.example.test",
        api_key="fake-api-key",
        admin_password="fake-admin-password",
        fixed_email="fixed@outlook.com",
    )

    account = mailbox.acquire_mailbox()

    assert mailbox.api == "https://mail.example.test"
    assert account.email == "fixed@outlook.com"
    assert account.external_id == ""
    assert account.extra == {}


def test_outlook_email_selects_first_usable_account_from_external_accounts(monkeypatch):
    session = FakeSession(
        [
            FakeResponse(
                {
                    "success": True,
                    "accounts": [
                        {"id": 1, "email": "bad@outlook.com", "status": "disabled"},
                        {
                            "id": 2,
                            "email": "ok@hotmail.com",
                            "status": "active",
                            "group_id": 7,
                            "group_name": "default",
                        },
                    ],
                }
            )
        ]
    )
    monkeypatch.setattr("requests.Session", lambda: session)

    mailbox = OutlookEmailMailbox(
        api_url="https://mail.example.test",
        api_key="fake-api-key",
        group_id="7",
        account_limit="2",
        account_sort_by="email",
        account_sort_order="asc",
        account_tag_ids="3,5",
        account_include_untagged="true",
    )

    account = mailbox.acquire_mailbox()

    assert account.email == "ok@hotmail.com"
    assert account.external_id == "2"
    assert session.calls[0]["url"] == "https://mail.example.test/api/external/accounts"
    assert session.calls[0]["headers"]["X-API-Key"] == "fake-api-key"
    assert session.calls[0]["kwargs"]["params"] == {
        "limit": 2,
        "offset": 0,
        "group_id": "7",
        "sort_by": "email",
        "sort_order": "asc",
        "tag_ids": "3,5",
        "include_untagged": "true",
    }


def test_outlook_email_alias_only_uses_alias_mailbox_and_keeps_external_id(monkeypatch):
    session = FakeSession(
        [
            FakeResponse(
                {
                    "success": True,
                    "accounts": [
                        {
                            "id": 1,
                            "email": "user@outlook.com",
                            "aliases": ["alias@example.com"],
                            "alias_count": 1,
                            "status": "active",
                        },
                    ],
                }
            ),
            FakeResponse({"success": True, "message": "ok"}),
            FakeResponse({"csrf_token": "csrf-token"}),
            FakeResponse({"success": True, "tags": []}),
            FakeResponse({"success": True, "tag": {"id": 11, "name": "占用中", "color": "#1a1a1a"}}),
            FakeResponse({"success": True, "message": "成功处理 1 个账号"}),
        ]
    )
    monkeypatch.setattr("requests.Session", lambda: session)

    mailbox = OutlookEmailMailbox(
        api_url="https://mail.example.test",
        api_key="fake-api-key",
        admin_password="fake-admin-password",
        use_aliases_only=True,
        reserve_tag_names="占用中",
    )

    account = mailbox.acquire_mailbox()

    assert account.email == "alias@example.com"
    assert account.external_id == "1"
    assert account.extra["metadata"] == {"alias_email": "alias@example.com", "source_email": "user@outlook.com"}
    assert session.calls[5]["kwargs"]["json"] == {"account_ids": [1], "tag_id": 11, "action": "add"}


def test_outlook_email_alias_only_does_not_fall_back_to_primary_email(monkeypatch):
    session = FakeSession(
        [
            FakeResponse(
                {
                    "success": True,
                    "accounts": [
                        {
                            "id": 1,
                            "email": "user@outlook.com",
                            "aliases": [],
                            "alias_count": 0,
                            "status": "active",
                        },
                    ],
                }
            )
        ]
    )
    monkeypatch.setattr("requests.Session", lambda: session)

    mailbox = OutlookEmailMailbox(
        api_url="https://mail.example.test",
        api_key="fake-api-key",
        use_aliases_only=True,
    )

    try:
        mailbox.acquire_mailbox()
    except RuntimeError as exc:
        assert "\u522b\u540d\u90ae\u7bb1" in str(exc)
    else:
        raise AssertionError("alias-only mode used a primary email without aliases")


def test_outlook_email_skips_accounts_with_custom_tag(monkeypatch):
    session = FakeSession(
        [
            FakeResponse(
                {
                    "success": True,
                    "accounts": [
                        {
                            "id": 1,
                            "email": "registered@outlook.com",
                            "status": "active",
                            "tags": [{"id": 9, "name": "已注册"}],
                        },
                        {
                            "id": 2,
                            "email": "fresh@outlook.com",
                            "status": "active",
                            "tags": [{"id": 10, "name": "可用"}],
                        },
                    ],
                }
            )
        ]
    )
    monkeypatch.setattr("requests.Session", lambda: session)

    mailbox = OutlookEmailMailbox(
        api_url="https://mail.example.test",
        api_key="fake-api-key",
        skip_tag_names="已注册",
    )

    assert mailbox.acquire_mailbox().email == "fresh@outlook.com"


def test_outlook_email_filters_before_ids_and_extracts_code(monkeypatch):
    old = {"id": "old", "body_preview": "Old code 000000"}
    new = {"id": "new", "body": "OpenAI code 123456", "folder": "junkemail"}
    session = FakeSession([FakeResponse({"emails": [old]}), FakeResponse({"emails": [old, new]}), FakeResponse({"emails": [old, new]})])
    monkeypatch.setattr("requests.Session", lambda: session)
    mailbox = OutlookEmailMailbox(api_url="https://mail.example.test", api_key="fake-api-key",
                                  fixed_email="user@outlook.com", email_top=10)
    account = mailbox.acquire_mailbox()
    before_ids = mailbox.get_current_ids(account)

    assert before_ids == {"old"}
    assert mailbox.wait_for_code(account, keyword="OpenAI", before_ids=before_ids, timeout=1) == "123456"
    assert [call["kwargs"]["params"] for call in session.calls] == [
        {"email": "user@outlook.com", "folder": "all", "top": 10},
    ] * 3


@pytest.mark.parametrize("restored_alias", [False, True])
def test_outlook_email_never_exposes_other_aliases(monkeypatch, restored_alias):
    alias = "target@example.test"
    items = [
        {"id": "plain", "subject": "Code", "from": "sender@example.test",
         "date": "2026-04-09T14:20:00Z", "body_preview": "Preview", "body": " Plain text\n",
         "to": "Example <TARGET@example.test>", "body_type": "text"},
        {"id": "html", "body": "<p>HTML body</p>", "to": alias, "body_type": "html"},
        {"id": "other", "body": "Other alias mail", "to": "another-target@example.test"},
        {"id": "unknown", "body": "No recipient proof"},
    ]
    session = FakeSession([FakeResponse({"emails": items, "resolved_email": "primary@example.test"}) for _ in range(5)])
    monkeypatch.setattr("requests.Session", lambda: session)
    mailbox = OutlookEmailMailbox(api_url="https://mail.example.test", api_key="fake-key")
    extra = {"metadata": {"alias_email": alias, "source_email": "primary@example.test"}} if restored_alias else {}
    account = MailboxAccount(alias, extra=extra)

    page = mailbox.list_messages(account)
    assert len(session.calls) == 1
    assert page.items == [
        MailboxMessageSummary("plain", "Code", "sender@example.test", "2026-04-09T14:20:00+00:00", "Preview"),
        MailboxMessageSummary("html"),
    ]
    plain = mailbox.get_message(account, "plain")
    assert (plain.body_text, plain.body_html, plain.to) == (" Plain text\n", "", "Example <TARGET@example.test>")
    markup = mailbox.get_message(account, "html")
    assert (markup.body_text, markup.body_html, markup.to) == ("", "<p>HTML body</p>", alias)
    assert mailbox.get_current_ids(account) == {"plain", "html"}
    with pytest.raises(MailboxMessageNotFoundError, match="other"):
        mailbox.get_message(account, "other")
    assert all(call["kwargs"]["params"]["email"] == alias for call in session.calls)


def test_outlook_email_reads_full_body_on_demand_using_admin_session(monkeypatch):
    email = "alias@example.test"
    summary = {"id": "imap:1:2", "folder": "junkemail", "id_mode": "uid", "to": email}
    session = FakeSession([
        FakeResponse({"emails": [summary], "matched_alias": email}), FakeResponse({"success": True}),
        FakeResponse({"csrf_token": "csrf-token"}),
        FakeResponse({"success": True, "email": {**summary, "body": "<p>Full body</p>", "body_type": "html"}}),
    ])
    monkeypatch.setattr("requests.Session", lambda: session)
    mailbox = OutlookEmailMailbox(api_url="https://mail.example.test", api_key="fake-key", admin_password="fake-password")

    assert mailbox.get_message(MailboxAccount(email), "imap:1:2").body_html == "<p>Full body</p>"
    assert session.calls[-1]["url"] == "https://mail.example.test/api/email/alias%40example.test/imap%3A1%3A2"
    assert session.calls[-1]["kwargs"]["params"] == {"folder": "junkemail", "id_mode": "uid"}


@pytest.mark.parametrize("status", [401, 502])
def test_outlook_email_read_error_propagates(monkeypatch, status):
    session = FakeSession([FakeResponse({"error": "upstream error"}, status_code=status)])
    monkeypatch.setattr("requests.Session", lambda: session)
    mailbox = OutlookEmailMailbox(api_url="https://mail.example.test", api_key="fake-key")
    with pytest.raises(RuntimeError):
        mailbox.list_messages(MailboxAccount("user@example.test"))



def test_outlook_email_requires_admin_access_when_list_has_no_body(monkeypatch):
    session = FakeSession([FakeResponse({"emails": [{"id": "message-1", "body_preview": "preview"}]})])
    monkeypatch.setattr("requests.Session", lambda: session)
    mailbox = OutlookEmailMailbox(api_url="https://mail.example.test", api_key="test-key")

    with pytest.raises(RuntimeError):
        mailbox.get_message(MailboxAccount("user@example.test"), "message-1")


def test_outlook_email_uses_admin_detail_for_full_html(monkeypatch):
    email = "alias@example.test"
    summary = {"id": "imap:1:2", "folder": "junkemail", "id_mode": "uid", "to": email}
    session = FakeSession([
        FakeResponse({"emails": [summary], "matched_alias": email}), FakeResponse({"success": True}),
        FakeResponse({"csrf_token": "csrf-token"}),
        FakeResponse({"success": True, "email": {**summary, "body": "<p>Full body</p>", "body_type": "html"}}),
    ])
    monkeypatch.setattr("requests.Session", lambda: session)
    mailbox = OutlookEmailMailbox(api_url="https://mail.example.test", api_key="test-key", admin_password="test-password")

    assert mailbox.get_message(MailboxAccount(email), "imap:1:2").body_html == "<p>Full body</p>"
    assert session.calls[-1]["url"] == "https://mail.example.test/api/email/alias%40example.test/imap%3A1%3A2"
    assert session.calls[-1]["kwargs"]["params"] == {"folder": "junkemail", "id_mode": "uid"}


def test_outlook_email_adds_registration_success_tag_via_admin_api(monkeypatch):
    session = FakeSession(
        [
            FakeResponse({"success": True, "message": "ok"}),
            FakeResponse({"csrf_token": "csrf-token"}),
            FakeResponse({"success": True, "tags": []}),
            FakeResponse({"success": True, "tag": {"id": 8, "name": "已注册", "color": "#1a1a1a"}}),
            FakeResponse({"success": True, "message": "成功处理 1 个账号"}),
        ]
    )
    monkeypatch.setattr("requests.Session", lambda: session)

    mailbox = OutlookEmailMailbox(
        api_url="https://mail.example.test",
        api_key="fake-api-key",
        admin_password="fake-admin-password",
        register_success_tag_names="已注册",
    )
    account = MailboxAccount("fresh@outlook.com", external_id="2")

    assert mailbox.on_registration_event(account, "registration_success") == ["\u5df2\u6ce8\u518c"]
    assert session.calls[0]["url"] == "https://mail.example.test/login"
    assert session.calls[0]["kwargs"]["json"] == {"password": "fake-admin-password"}
    assert session.calls[3]["url"] == "https://mail.example.test/api/tags"
    assert session.calls[4]["url"] == "https://mail.example.test/api/accounts/tags"
    assert session.calls[4]["kwargs"]["json"] == {"account_ids": [2], "tag_id": 8, "action": "add"}
    assert session.calls[4]["headers"]["X-CSRFToken"] == "csrf-token"


def test_outlook_email_reserves_selected_account_via_admin_tag(monkeypatch):
    session = FakeSession(
        [
            FakeResponse(
                {
                    "success": True,
                    "accounts": [
                        {"id": 2, "email": "fresh@outlook.com", "status": "active"},
                    ],
                }
            ),
            FakeResponse({"success": True, "message": "ok"}),
            FakeResponse({"csrf_token": "csrf-token"}),
            FakeResponse({"success": True, "tags": []}),
            FakeResponse({"success": True, "tag": {"id": 11, "name": "占用中", "color": "#1a1a1a"}}),
            FakeResponse({"success": True, "message": "成功处理 1 个账号"}),
        ]
    )
    monkeypatch.setattr("requests.Session", lambda: session)

    mailbox = OutlookEmailMailbox(
        api_url="https://mail.example.test",
        api_key="fake-api-key",
        admin_password="fake-admin-password",
        reserve_tag_names="占用中",
    )

    account = mailbox.acquire_mailbox()

    assert account.email == "fresh@outlook.com"
    assert session.calls[0]["url"] == "https://mail.example.test/api/external/accounts"
    assert session.calls[5]["url"] == "https://mail.example.test/api/accounts/tags"
    assert session.calls[5]["kwargs"]["json"] == {"account_ids": [2], "tag_id": 11, "action": "add"}
    assert session.calls[5]["headers"]["X-CSRFToken"] == "csrf-token"


def test_outlook_email_skips_reserved_accounts_even_without_skip_tag_config(monkeypatch):
    session = FakeSession(
        [
            FakeResponse(
                {
                    "success": True,
                    "accounts": [
                        {
                            "id": 1,
                            "email": "reserved@outlook.com",
                            "status": "active",
                            "tags": [{"id": 11, "name": "占用中"}],
                        },
                        {"id": 2, "email": "fresh@outlook.com", "status": "active"},
                    ],
                }
            ),
            FakeResponse({"success": True, "message": "ok"}),
            FakeResponse({"csrf_token": "csrf-token"}),
            FakeResponse({"success": True, "tags": [{"id": 11, "name": "占用中"}]}),
            FakeResponse({"success": True, "message": "成功处理 1 个账号"}),
        ]
    )
    monkeypatch.setattr("requests.Session", lambda: session)

    mailbox = OutlookEmailMailbox(
        api_url="https://mail.example.test",
        api_key="fake-api-key",
        admin_password="fake-admin-password",
        reserve_tag_names="占用中",
    )

    account = mailbox.acquire_mailbox()

    assert account.email == "fresh@outlook.com"
    assert session.calls[4]["kwargs"]["json"] == {"account_ids": [2], "tag_id": 11, "action": "add"}


def test_outlook_email_provider_definition_and_factory_are_wired():
    ProviderDefinitionsRepository().ensure_seeded()

    definition = ProviderDefinitionsRepository().get_by_key("mailbox", "outlook_email_api")
    mailbox = create_mailbox(
        "outlook_email_api",
        extra={
            "outlook_email_api_url": "https://mail.example.test",
            "outlook_email_api_key": "fake-api-key",
            "outlook_email_fixed_email": "fixed@outlook.com",
        },
    )

    assert definition is not None
    assert definition.driver_type == "outlook_email_api"
    field_keys = {field["key"] for field in definition.get_fields()}
    assert "outlook_email_reserve_tag_names" in field_keys
    assert "outlook_email_use_aliases_only" in field_keys
    assert isinstance(mailbox, OutlookEmailMailbox)
    assert mailbox.acquire_mailbox().email == "fixed@outlook.com"


def test_register_success_marks_outlook_email_resource(monkeypatch):
    from app.providers import provider_factory

    account = SimpleNamespace(email="registered@outlook.com")
    monkeypatch.setattr(provider_factory, "_outlook_mailbox_account_from_platform_account",
                        lambda saved: MailboxAccount(saved.email, external_id="42"))

    class FakeMailbox:
        def __init__(self):
            self.marked = []

        def on_registration_event(self, mailbox_account, event):
            self.marked.append((mailbox_account.email, mailbox_account.external_id))
            return ["已注册"]

    mailbox = FakeMailbox()
    log_lines: list[tuple[str, str]] = []
    logger = SimpleNamespace(log=lambda message, level="info": log_lines.append((level, message)))

    provider_factory.mark_outlook_mailbox_event(mailbox, account, "registration_success", logger.log)

    assert mailbox.marked == [("registered@outlook.com", "42")]
    assert log_lines == [("info", "outlookEmail 注册成功后已打标签: 已注册")]


def test_laoudo_is_excluded_from_automatic_fallback_but_can_be_primary(monkeypatch):
    from app.providers import provider_factory

    assert LaoudoMailbox.supports_fallback is False
    monkeypatch.setattr(provider_factory.ProviderDefinitionsRepository, "get_by_key", lambda _self, _kind, key: SimpleNamespace(provider_key=key, driver_type="laoudo_api" if key == "laoudo_api" else "basic") if key in {"laoudo_api", "primary"} else None)
    monkeypatch.setattr(provider_factory.ProviderSettingsRepository, "list_enabled", lambda _self, _kind: [(None, SimpleNamespace(provider_key="laoudo_api", driver_type="laoudo_api"))])
    monkeypatch.setattr(provider_factory.ProviderSettingsRepository, "resolve_runtime_settings", lambda *_args: {})
    monkeypatch.setattr(provider_factory, "create_configured_provider", lambda definition, *_args: Mock(spec=LaoudoMailbox) if definition.driver_type == "laoudo_api" else BaseMailboxFixture())

    explicit = provider_factory.create_mailbox("laoudo_api")
    assert isinstance(explicit, LaoudoMailbox)

    monkeypatch.setattr(provider_factory, "get_provider_class", lambda _kind, driver: LaoudoMailbox if driver == "laoudo_api" else BaseMailboxFixture)
    result = provider_factory.create_mailbox("primary")
    assert isinstance(result, BaseMailboxFixture)
    result = provider_factory.create_mailbox("primary", {"mail_provider_fallbacks": ["laoudo_api"]})
    assert isinstance(result, BaseMailboxFixture)
    assert "laoudo_api" not in inspect.getsource(provider_factory.create_mailbox)


class BaseMailboxFixture(BaseMailbox):
    messages = {}

    def acquire_mailbox(self):
        return MailboxAccount("fixture@example.test")

    def list_messages(self, account, *, limit=20, cursor=None):
        return MailboxMessagePage(items=[MailboxMessageSummary(id) for id in self.messages])

    def get_message(self, account, message_id):
        return MailboxMessageDetail(message_id, body_text=self.messages[message_id])


def test_base_mailbox_default_wait_filters_ids_and_times_out():
    class FetchMailbox(BaseMailboxFixture):
        messages = {"old": "OpenAI code 000000", "new": "OPENAI verification 123456"}

    mailbox = FetchMailbox()
    account = mailbox.acquire_mailbox()
    assert mailbox.wait_for_code(account, keyword="openai", before_ids={"old"}) == "123456"
    assert mailbox.wait_for_code(account, code_pattern=r"(123456)") == "123456"
    with pytest.raises(TimeoutError):
        mailbox.wait_for_code(account, keyword="missing", timeout=0)


def test_base_mailbox_extracts_links_from_details():
    class IterMailbox(BaseMailboxFixture):
        messages = {"new": "OpenAI https://example.test/verify?token=abc"}

    assert IterMailbox().wait_for_link(MailboxAccount("mail@example.test"), keyword="openai") == "https://example.test/verify?token=abc"


def test_base_mailbox_keeps_email_query_in_links_but_ignores_email_digits_for_codes():
    class AddressMailbox(BaseMailboxFixture):
        messages = {"new": "https://example.test/verify?email=user123456@example.com&token=abc"}

    mailbox = AddressMailbox()
    account = mailbox.acquire_mailbox()
    assert mailbox.wait_for_link(account) == "https://example.test/verify?email=user123456@example.com&token=abc"
    with pytest.raises(TimeoutError):
        mailbox.wait_for_code(account, timeout=0.01)


def test_fallback_mailbox_delegates_registration_event():
    class EventMailbox(BaseMailboxFixture):
        def on_registration_event(self, account, event):
            return [event]

    account = MailboxAccount("mail@example.test", extra={"mailbox_provider_key": "fixture"})
    assert FallbackMailbox([ ("fixture", EventMailbox()) ]).on_registration_event(account, "registration_success") == ["registration_success"]


def test_fallback_mailbox_missing_context_uses_mailbox_context_error():
    from providers.mailbox.base import MailboxContextError

    with pytest.raises(MailboxContextError):
        FallbackMailbox([]).on_registration_event(MailboxAccount("missing@example.test"), "registration_success")


def test_outlook_event_failure_does_not_retry_saved_mailbox(monkeypatch):
    from app.providers import provider_factory

    class FailingMailbox(BaseMailboxFixture):
        def on_registration_event(self, account, event):
            raise RuntimeError("admin API failed")

    account = SimpleNamespace(email="mail@example.test")
    monkeypatch.setattr(provider_factory, "_outlook_mailbox_account_from_platform_account",
                        lambda saved: MailboxAccount(saved.email))
    saved_calls = []
    monkeypatch.setattr(provider_factory, "create_saved_mailbox", lambda key: saved_calls.append(key) or FailingMailbox())
    log_lines = []

    provider_factory.mark_outlook_mailbox_event(FailingMailbox(), account, "registration_success", lambda message, **kwargs: log_lines.append(message))
    provider_factory.mark_outlook_mailbox_event(FailingMailbox(), account, "unknown_event", lambda message, **kwargs: log_lines.append(message))

    assert saved_calls == []
    assert len(log_lines) == 1
