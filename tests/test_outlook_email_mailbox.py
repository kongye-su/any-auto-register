"""outlookEmail mailbox provider tests."""
from __future__ import annotations

import json
import inspect
from types import SimpleNamespace

import pytest

from app.providers.provider_factory import create_mailbox
from providers.mailbox.outlook_email import OutlookEmailMailbox
from providers.mailbox.base import BaseMailbox, FallbackMailbox, MailboxAccount
from providers.mailbox.laoudo import LaoudoMailbox
from db.provider_definitions_repository import ProviderDefinitionsRepository


class FakeResponse:
    def __init__(self, payload, *, status_code: int = 200):
        self.payload = payload
        self.status_code = status_code

    def json(self):
        return self.payload


class FakeSession:
    def __init__(self, responses):
        self.responses = list(responses)
        self.headers = {}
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

    account = mailbox.get_email()

    serialized_extra = json.dumps(account.extra, ensure_ascii=False)
    assert mailbox.api == "https://mail.example.test"
    assert account.email == "fixed@outlook.com"
    assert account.account_id == "fixed@outlook.com"
    assert account.extra["provider_account"]["credentials"] == {}
    assert "fake-api-key" not in serialized_extra
    assert "fake-admin-password" not in serialized_extra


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

    account = mailbox.get_email()

    assert account.email == "ok@hotmail.com"
    assert account.account_id == "2"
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


def test_outlook_email_alias_only_uses_alias_mailbox_and_keeps_account_id(monkeypatch):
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

    account = mailbox.get_email()

    assert account.email == "alias@example.com"
    assert account.account_id == "1"
    assert account.extra["provider_resource"]["handle"] == "alias@example.com"
    metadata = account.extra["provider_resource"]["metadata"]
    assert metadata["email"] == "alias@example.com"
    assert metadata["source_email"] == "user@outlook.com"
    assert metadata["source"] == "account_alias"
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
        mailbox.get_email()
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

    assert mailbox.get_email().email == "fresh@outlook.com"


def test_outlook_email_filters_before_ids_and_extracts_code(monkeypatch):
    session = FakeSession(
        [
            FakeResponse(
                {
                    "success": True,
                    "emails": [
                        {
                            "id": "old",
                            "subject": "OpenAI verification",
                            "body_preview": "Old code 000000",
                            "folder": "inbox",
                        }
                    ],
                }
            ),
            FakeResponse(
                {
                    "success": True,
                    "emails": [
                        {
                            "id": "old",
                            "subject": "OpenAI verification",
                            "body_preview": "Old code 000000",
                            "folder": "inbox",
                        },
                        {
                            "id": "new",
                            "subject": "OpenAI verification code",
                            "body_preview": "Your code is 123456",
                            "folder": "junkemail",
                        },
                    ],
                }
            ),
        ]
    )
    monkeypatch.setattr("requests.Session", lambda: session)

    mailbox = OutlookEmailMailbox(
        api_url="https://mail.example.test",
        api_key="fake-api-key",
        fixed_email="user@outlook.com",
        email_folder="all",
        email_top="10",
    )
    account = mailbox.get_email()
    before_ids = mailbox.get_current_ids(account)

    code = mailbox.wait_for_code(account, keyword="OpenAI", before_ids=before_ids, timeout=1)

    assert before_ids == {"old"}
    assert code == "123456"
    assert session.calls[1]["url"] == "https://mail.example.test/api/external/emails"
    assert session.calls[1]["kwargs"]["params"] == {
        "email": "user@outlook.com",
        "folder": "all",
        "top": 10,
        "keyword": "OpenAI",
    }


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
    account = mailbox._build_account(
        email="fresh@outlook.com",
        account_id="2",
        source="account_list",
        raw={"id": 2, "email": "fresh@outlook.com"},
    )

    assert mailbox.mark_registration_success(account) == ["已注册"]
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

    account = mailbox.get_email()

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

    account = mailbox.get_email()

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
    assert mailbox.get_email().email == "fixed@outlook.com"


def test_register_success_marks_outlook_email_resource():
    from app.providers.provider_factory import mark_outlook_mailbox_event

    account = SimpleNamespace(
        email="registered@outlook.com",
        extra={
            "provider_resources": [
                {
                    "provider_type": "mailbox",
                    "provider_name": "outlook_email",
                    "resource_identifier": "42",
                    "handle": "registered@outlook.com",
                }
            ]
        },
    )

    class FakeMailbox:
        def __init__(self):
            self.marked = []

        def on_registration_event(self, mailbox_account, event):
            self.marked.append((mailbox_account.email, mailbox_account.account_id))
            return ["已注册"]

    mailbox = FakeMailbox()
    log_lines: list[tuple[str, str]] = []
    logger = SimpleNamespace(log=lambda message, level="info": log_lines.append((level, message)))

    mark_outlook_mailbox_event(mailbox, account, "registration_success", logger.log)

    assert mailbox.marked == [("registered@outlook.com", "42")]
    assert log_lines == [("info", "outlookEmail 注册成功后已打标签: 已注册")]


def test_laoudo_is_excluded_from_automatic_fallback_but_can_be_primary(monkeypatch):
    from app.providers import provider_factory
    from providers import register_provider

    assert LaoudoMailbox.supports_fallback is False
    monkeypatch.setattr(provider_factory.ProviderDefinitionsRepository, "get_by_key", lambda _self, _kind, key: SimpleNamespace(provider_key=key, driver_type="laoudo_api" if key == "laoudo_api" else "basic") if key in {"laoudo_api", "primary"} else None)
    monkeypatch.setattr(provider_factory.ProviderSettingsRepository, "list_enabled", lambda _self, _kind: [(None, SimpleNamespace(provider_key="laoudo_api", driver_type="laoudo_api"))])
    monkeypatch.setattr(provider_factory.ProviderSettingsRepository, "resolve_runtime_settings", lambda *_args: {})
    monkeypatch.setattr(provider_factory, "create_configured_provider", lambda definition, *_args: LaoudoMailbox("token", "user@laoudo.test", "id") if definition.driver_type == "laoudo_api" else BaseMailboxFixture())

    explicit = provider_factory.create_mailbox("laoudo_api")
    assert isinstance(explicit, LaoudoMailbox)

    monkeypatch.setattr(provider_factory, "get_provider_class", lambda _kind, driver: LaoudoMailbox if driver == "laoudo_api" else BaseMailboxFixture)
    result = provider_factory.create_mailbox("primary")
    assert isinstance(result, BaseMailboxFixture)
    result = provider_factory.create_mailbox("primary", {"mail_provider_fallbacks": ["laoudo_api"]})
    assert isinstance(result, BaseMailboxFixture)
    assert "laoudo_api" not in inspect.getsource(provider_factory.create_mailbox)


class BaseMailboxFixture(BaseMailbox):
    def get_email(self):
        return MailboxAccount("fixture@example.test")

    def get_current_ids(self, account):
        return set()


def test_base_mailbox_default_polling_fetch_hook_and_timeout():
    class FetchMailbox(BaseMailbox):
        def get_email(self):
            return MailboxAccount("mail@example.test")

        def get_current_ids(self, account):
            return set()

        def _fetch_messages(self, account):
            return [("old", "OpenAI code 000000"), ("new", "OPENAI verification 123456")]

    mailbox = FetchMailbox()
    account = mailbox.get_email()
    assert mailbox.wait_for_code(account, keyword="openai", before_ids={"old"}) == "123456"
    assert mailbox.wait_for_code(account, code_pattern=r"(123456)") == "123456"
    with pytest.raises(TimeoutError):
        mailbox.wait_for_code(account, keyword="missing", timeout=0)


def test_base_mailbox_iter_hook_extracts_links():
    class IterMailbox(BaseMailbox):
        def get_email(self):
            return MailboxAccount("mail@example.test")

        def get_current_ids(self, account):
            return set()

        def _iter_new_messages(self, account, seen, keyword=""):
            message_id = "new"
            if message_id not in seen:
                seen.add(message_id)
                yield message_id, "OpenAI https://example.test/verify?token=abc"

    assert IterMailbox().wait_for_link(MailboxAccount("mail@example.test"), keyword="openai") == "https://example.test/verify?token=abc"


def test_base_mailbox_keeps_email_query_in_links_but_ignores_email_digits_for_codes():
    class AddressMailbox(BaseMailbox):
        def get_email(self):
            return MailboxAccount("user123456@example.com")

        def get_current_ids(self, account):
            return set()

        def _fetch_messages(self, account):
            return [("new", "https://example.test/verify?email=user123456@example.com&token=abc")]

    mailbox = AddressMailbox()
    account = mailbox.get_email()
    assert mailbox.wait_for_link(account) == "https://example.test/verify?email=user123456@example.com&token=abc"
    with pytest.raises(TimeoutError):
        mailbox.wait_for_code(account, timeout=0.01)


def test_fallback_mailbox_delegates_registration_event():
    class EventMailbox(BaseMailbox):
        def get_email(self):
            return MailboxAccount("mail@example.test")

        def get_current_ids(self, account):
            return set()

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

    class FailingMailbox(BaseMailbox):
        def get_email(self):
            return MailboxAccount("mail@example.test")

        def get_current_ids(self, account):
            return set()

        def on_registration_event(self, account, event):
            raise RuntimeError("admin API failed")

    account = SimpleNamespace(email="mail@example.test", extra={"provider_resources": [{"provider_name": "outlook_email", "handle": "mail@example.test"}]})
    saved_calls = []
    monkeypatch.setattr(provider_factory, "create_saved_mailbox", lambda key: saved_calls.append(key) or FailingMailbox())
    log_lines = []

    provider_factory.mark_outlook_mailbox_event(FailingMailbox(), account, "registration_success", lambda message, **kwargs: log_lines.append(message))
    provider_factory.mark_outlook_mailbox_event(FailingMailbox(), account, "unknown_event", lambda message, **kwargs: log_lines.append(message))

    assert saved_calls == []
    assert len(log_lines) == 1
