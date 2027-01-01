from __future__ import annotations

from unittest.mock import Mock

import pytest

from providers.mailbox.base import (
    MailboxAccount, MailboxMessageDetail, MailboxMessagePage, MailboxMessageSummary,
)
from providers.mailbox.ddg_email import DDGEmailMailbox
from db.provider_definitions_repository import ProviderDefinitionsRepository


def test_ddg_email_provider_definition_exposes_cfworker_toggle_fields():
    repo = ProviderDefinitionsRepository()
    repo.ensure_seeded()

    definition = repo.get_by_key("mailbox", "ddg_email")
    assert definition is not None
    fields = {field["key"]: field for field in definition.get_fields()}

    assert fields["ddg_use_cfworker"]["type"] == "toggle"
    assert fields["ddg_use_cfworker"]["default_value"] == "false"
    assert "ddg_cfworker_api_url" in fields
    assert "ddg_cfworker_admin_token" in fields
    assert "ddg_cfworker_email" in fields
    assert "ddg_imap_host" in fields


def test_ddg_email_cfworker_mode_delegates_to_configured_mailbox(monkeypatch):
    page = MailboxMessagePage(items=[MailboxMessageSummary(id="mail-1")])
    detail = MailboxMessageDetail(id="mail-1", body_text="verification email")
    link = "https://example.test/verify?token=abc"

    class FakeCFWorkerMailbox:
        def __init__(self, **config):
            self.config = config
            self.list_messages = Mock(return_value=page)
            self.get_message = Mock(return_value=detail)
            self.get_current_ids = Mock(return_value={"mail-1"})
            self.wait_for_code = Mock(return_value="123456")
            self.wait_for_link = Mock(return_value=link)

    monkeypatch.setattr("providers.mailbox.ddg_email.CFWorkerMailbox", FakeCFWorkerMailbox)

    mailbox = DDGEmailMailbox(
        bearer="ddg-token",
        use_cfworker=True,
        cfworker_api_url="https://worker.example.test",
        cfworker_admin_token="admin-token",
        cfworker_email="forward@example.test",
        proxy="http://proxy.example.test:8080",
    )

    alias = MailboxAccount(email="alias@duck.com", external_id="alias")
    forwarded = MailboxAccount(email="forward@example.test", external_id="")
    before_ids = {"mail-0"}
    pattern = r"(\d{6})"

    assert mailbox.list_messages(alias, limit=1, cursor="next") is page
    assert mailbox.get_message(alias, "mail-1") is detail
    assert mailbox.get_current_ids(alias) == {"mail-1"}
    assert mailbox.wait_for_code(alias, "Example", 30, before_ids, pattern) == "123456"
    assert mailbox.wait_for_link(alias, "Example", 30, before_ids) == link

    fake = mailbox._cfworker
    assert fake.config == {
        "api_url": "https://worker.example.test", "admin_token": "admin-token",
        "domain": "", "fingerprint": "", "proxy": "http://proxy.example.test:8080",
    }
    fake.list_messages.assert_called_once_with(forwarded, limit=1, cursor="next")
    fake.get_message.assert_called_once_with(forwarded, "mail-1")
    fake.get_current_ids.assert_called_once_with(forwarded)
    fake.wait_for_code.assert_called_once_with(forwarded, "Example", 30, before_ids, pattern)
    fake.wait_for_link.assert_called_once_with(forwarded, "Example", 30, before_ids)


def test_ddg_email_cfworker_mode_requires_worker_api_url():
    with pytest.raises(RuntimeError, match="CF Worker API 地址"):
        DDGEmailMailbox(use_cfworker=True, cfworker_email="forward@example.test")


def test_ddg_email_cfworker_mode_requires_worker_email():
    with pytest.raises(RuntimeError, match="CF Worker 邮箱地址"):
        DDGEmailMailbox(use_cfworker=True, cfworker_api_url="https://worker.example.test")
