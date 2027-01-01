from types import SimpleNamespace
from unittest.mock import call, create_autospec

import pytest

from providers.mailbox import base
from providers.mailbox.base import (
    BaseMailbox,
    FallbackMailbox,
    MailboxAccount,
    MailboxContextError,
    MailboxMessageDetail,
    MailboxMessageNotFoundError,
    MailboxMessagePage,
    MailboxMessageSummary,
)


class StubMailbox(BaseMailbox):
    def __init__(self):
        self.account = MailboxAccount("mail@example.test")
        self.pages = iter(())
        self.details = {}
        self.list_calls = []
        self.detail_calls = []

    def acquire_mailbox(self):
        return self.account

    def list_messages(self, account, *, limit=20, cursor=None):
        assert account is self.account
        self.list_calls.append((limit, cursor))
        page = next(self.pages)
        if isinstance(page, Exception):
            raise page
        return page

    def get_message(self, account, message_id):
        assert account is self.account
        self.detail_calls.append(message_id)
        if message_id not in self.details:
            raise MailboxMessageNotFoundError(message_id)
        return self.details[message_id]


@pytest.fixture
def clock(monkeypatch):
    clock = SimpleNamespace(now=0, sleeps=[])

    def sleep(seconds):
        clock.sleeps.append(seconds)
        clock.now += seconds

    monkeypatch.setattr(base, "time", SimpleNamespace(monotonic=lambda: clock.now, sleep=sleep))
    return clock


@pytest.mark.parametrize(
    "fields, expected",
    [
        ({"external_id": "token"}, ("token", {})),
        ({"external_id": "mail-id", "extra": {"auth": {"session_token": "token"}}},
         ("mail-id", {"auth": {"session_token": "token"}})),
        ({}, ("", {})),
    ],
    ids=["token-only", "id-and-token", "email-only"],
)
def test_mailbox_account_access_handles(fields, expected):
    account = MailboxAccount("mail@example.test", **fields)
    assert account.email == "mail@example.test"
    assert (account.external_id, account.extra) == expected
    assert not hasattr(account, "account_id")


def test_base_contract_defines_only_new_abstract_methods():
    assert BaseMailbox.__abstractmethods__ == {"acquire_mailbox", "list_messages", "get_message"}
    assert not hasattr(BaseMailbox, "get_email")
    assert not hasattr(BaseMailbox, "_fetch_messages")


def test_list_and_detail_are_single_reads(clock):
    mailbox = StubMailbox()
    account = mailbox.acquire_mailbox()
    page = MailboxMessagePage(
        [MailboxMessageSummary("first", subject="Hello", preview="Preview")],
        has_more=True, next_cursor="next", is_complete=False,
    )
    mailbox.pages = iter([page])
    detail = MailboxMessageDetail("first", body_text="Hello", body_html="<p>Hello</p>")
    mailbox.details["first"] = detail

    assert mailbox.list_messages(account, limit=5, cursor="previous") is page
    assert mailbox.detail_calls == []
    assert mailbox.get_message(account, "first") is detail
    with pytest.raises(MailboxMessageNotFoundError, match="missing"):
        mailbox.get_message(account, "missing")
    assert mailbox.list_calls == [(5, "previous")]
    assert mailbox.detail_calls == ["first", "missing"]
    assert clock.sleeps == []


def test_default_snapshot_uses_wider_summary_window(clock):
    mailbox = StubMailbox()
    mailbox.pages = iter([MailboxMessagePage([MailboxMessageSummary("old")])])

    assert mailbox.get_current_ids(mailbox.account) == {"old"}
    assert mailbox.list_calls == [(100, None)]
    assert mailbox.detail_calls == []
    assert clock.sleeps == []
    assert mailbox.on_registration_event(mailbox.account, "registration_success") == []


@pytest.mark.parametrize(
    "method, bodies, expected",
    [
        ("wait_for_code", {"body_text": "ExampleCorp code: 123456"}, "123456"),
        ("wait_for_link", {"body_html": '<a href="https://example.test/verify">ExampleCorp</a>'},
         "https://example.test/verify"),
    ],
)
def test_wait_skips_seen_ids_and_checks_body_for_keyword(clock, method, bodies, expected):
    mailbox = StubMailbox()
    old = MailboxMessageSummary("old")
    unrelated = MailboxMessageSummary("unrelated")
    new = MailboxMessageSummary("new", subject="Hello")
    mailbox.pages = iter([MailboxMessagePage([old, unrelated]), MailboxMessagePage([old, unrelated, new])])
    mailbox.details = {
        "unrelated": MailboxMessageDetail(
            "unrelated", body_text="Other company 654321 https://example.test/confirm",
            metadata={"verification_code": "000000"},
        ),
        "new": MailboxMessageDetail("new", **bodies),
    }
    before_ids = {"old"}

    wait = getattr(mailbox, method)
    assert wait(mailbox.account, keyword="EXAMPLECORP", before_ids=before_ids) == expected
    assert before_ids == {"old"}
    assert mailbox.detail_calls == ["unrelated", "new"]
    assert len(mailbox.list_calls) == 2
    assert clock.sleeps == [mailbox.poll_interval]


@pytest.mark.parametrize("metadata, expected", [({"verification_code": "043210"}, "043210"), ({}, "ZX42")])
def test_wait_for_code_prefers_metadata_then_custom_pattern(clock, metadata, expected):
    mailbox = StubMailbox()
    mailbox.pages = iter([MailboxMessagePage([MailboxMessageSummary("new")])])
    mailbox.details["new"] = MailboxMessageDetail("new", body_text="Code: ZX42", metadata=metadata)

    assert mailbox.wait_for_code(mailbox.account, code_pattern=r"Code: ([A-Z0-9]+)") == expected
    assert clock.sleeps == []


def test_wait_retries_transient_reads(clock, monkeypatch):
    mailbox = StubMailbox()
    page = MailboxMessagePage([MailboxMessageSummary("new"), MailboxMessageSummary("other")])
    mailbox.pages = iter([OSError("list failed"), page, page])
    mailbox.details["other"] = MailboxMessageDetail("other")
    get_message = mailbox.get_message

    def transient_get_message(account, message_id):
        if message_id == "new" and message_id not in mailbox.detail_calls:
            mailbox.detail_calls.append(message_id)
            raise OSError("detail failed")
        return get_message(account, message_id)

    monkeypatch.setattr(mailbox, "get_message", transient_get_message)
    mailbox.details["new"] = MailboxMessageDetail("new", body_text="Code: 123456")

    assert mailbox.wait_for_code(mailbox.account) == "123456"
    assert mailbox.detail_calls == ["new", "other", "new"]
    assert clock.sleeps == [mailbox.poll_interval, mailbox.poll_interval]


@pytest.mark.parametrize("method", ["wait_for_code", "wait_for_link"])
def test_wait_stops_at_timeout(clock, method):
    mailbox = StubMailbox()
    mailbox.pages = iter([MailboxMessagePage()])

    with pytest.raises(TimeoutError, match=r"\(1s\)"):
        getattr(mailbox, method)(mailbox.account, timeout=1)
    assert mailbox.list_calls == [(20, None)]
    assert mailbox.detail_calls == []
    assert clock.sleeps == [1]


@pytest.fixture
def fallback():
    first, selected, last = (create_autospec(BaseMailbox, instance=True) for _ in range(3))
    first.acquire_mailbox.side_effect = OSError("provider unavailable")
    selected.acquire_mailbox.return_value = MailboxAccount(
        "mail@example.test", "mail-id", {"mailbox_provider_key": "short_name", "auth": {"session_token": "token"}},
    )
    mailbox = FallbackMailbox([("first_api", first), ("selected_api", selected), ("last_api", last)])
    account = mailbox.acquire_mailbox()
    assert account.extra == {"mailbox_provider_key": "selected_api", "auth": {"session_token": "token"}}
    assert (account.email, account.external_id) == ("mail@example.test", "mail-id")
    assert first.mock_calls == selected.mock_calls == [call.acquire_mailbox()]
    assert last.mock_calls == []
    return mailbox, account, first, selected, last


@pytest.mark.parametrize(
    "method, args, kwargs",
    [
        ("list_messages", (), {"limit": 5, "cursor": "next"}),
        ("get_message", ("first",), {}),
        ("get_current_ids", (), {}),
        ("wait_for_code", (), {"keyword": "code", "timeout": 1, "before_ids": {"old"}, "code_pattern": r"\d+"}),
        ("wait_for_link", (), {"keyword": "link", "timeout": 1, "before_ids": {"old"}}),
        ("on_registration_event", ("registration_success",), {}),
    ],
)
def test_fallback_delegates_to_original_provider_even_on_error(fallback, method, args, kwargs):
    mailbox, account, first, selected, last = fallback
    delegated = getattr(selected, method)
    assert getattr(mailbox, method)(account, *args, **kwargs) is delegated.return_value

    error = OSError("provider read failed")
    delegated.side_effect = error
    with pytest.raises(OSError) as exc:
        getattr(mailbox, method)(account, *args, **kwargs)
    assert exc.value is error
    assert delegated.call_args_list == [call(account, *args, **kwargs)] * 2
    assert first.mock_calls == [call.acquire_mailbox()]
    assert selected.acquire_mailbox.call_count == 1
    assert last.mock_calls == []


def test_fallback_does_not_route_by_email_without_registered_key(fallback):
    mailbox, account, first, selected, last = fallback
    for extra in ({}, {"mailbox_provider_key": "unknown_api"}):
        with pytest.raises(MailboxContextError):
            mailbox.list_messages(MailboxAccount(account.email, account.external_id, extra))
    assert first.mock_calls == selected.mock_calls == [call.acquire_mailbox()]
    assert last.mock_calls == []
