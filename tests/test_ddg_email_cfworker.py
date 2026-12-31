from __future__ import annotations

import pytest

from providers.mailbox.base import MailboxAccount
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
    instances = []

    class FakeCFWorkerMailbox:
        def __init__(
            self,
            api_url: str,
            admin_token: str = "",
            domain: str = "",
            fingerprint: str = "",
            proxy: str | None = None,
        ):
            self.api_url = api_url
            self.admin_token = admin_token
            self.domain = domain
            self.fingerprint = fingerprint
            self.proxy = proxy
            self.current_ids_calls = []
            self.wait_for_code_calls = []
            instances.append(self)

        def get_current_ids(self, account: MailboxAccount) -> set:
            self.current_ids_calls.append(account)
            return {"mail-1"}

        def wait_for_code(
            self,
            account: MailboxAccount,
            keyword: str = "",
            timeout: int = 120,
            before_ids: set | None = None,
            code_pattern: str | None = None,
        ) -> str:
            self.wait_for_code_calls.append((account, keyword, timeout, before_ids, code_pattern))
            return "123456"

    monkeypatch.setattr("providers.mailbox.ddg_email.CFWorkerMailbox", FakeCFWorkerMailbox)

    mailbox = DDGEmailMailbox(
        bearer="ddg-token",
        use_cfworker=True,
        cfworker_api_url="https://worker.example.test",
        cfworker_admin_token="admin-token",
        cfworker_email="forward@example.test",
        proxy="http://proxy.example.test:8080",
    )

    ids = mailbox.get_current_ids(MailboxAccount(email="alias@duck.com", account_id="alias"))
    code = mailbox.wait_for_code(
        MailboxAccount(email="alias@duck.com", account_id="alias"),
        keyword="OpenAI",
        timeout=30,
        before_ids={"mail-0"},
        code_pattern=r"(\d{6})",
    )

    fake = instances[0]
    assert fake.api_url == "https://worker.example.test"
    assert fake.admin_token == "admin-token"
    assert fake.domain == ""
    assert fake.fingerprint == ""
    assert fake.proxy == "http://proxy.example.test:8080"
    assert ids == {"mail-1"}
    assert code == "123456"
    assert fake.current_ids_calls[0].email == "forward@example.test"
    assert fake.wait_for_code_calls[0][0].email == "forward@example.test"
    assert fake.wait_for_code_calls[0][1:] == ("OpenAI", 30, {"mail-0"}, r"(\d{6})")


def test_ddg_email_cfworker_mode_requires_worker_api_url():
    with pytest.raises(RuntimeError, match="CF Worker API 地址"):
        DDGEmailMailbox(use_cfworker=True, cfworker_email="forward@example.test")


def test_ddg_email_cfworker_mode_requires_worker_email():
    with pytest.raises(RuntimeError, match="CF Worker 邮箱地址"):
        DDGEmailMailbox(use_cfworker=True, cfworker_api_url="https://worker.example.test")


def test_ddg_email_cfworker_mode_uses_base_polling_for_links(monkeypatch):
    class FakeCFWorkerMailbox:
        def _fetch_messages(self, account):
            return [("message-1", "OpenAI https://example.test/verify?token=abc")]

        def get_current_ids(self, account):
            return set()

    mailbox = DDGEmailMailbox.__new__(DDGEmailMailbox)
    mailbox.use_cfworker = True
    mailbox._cfworker = FakeCFWorkerMailbox()
    mailbox.cfworker_email = "forward@example.test"

    assert mailbox.wait_for_link(MailboxAccount("alias@duck.com"), keyword="openai", timeout=1) == "https://example.test/verify?token=abc"
