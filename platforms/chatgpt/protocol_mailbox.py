"""ChatGPT 协议邮箱注册邮箱适配服务。"""
from __future__ import annotations


class _MailboxEmailService:
    def __init__(self, *, mailbox, mailbox_account, provider: str):
        self.service_type = type("ST", (), {"value": provider})()
        self._mailbox = mailbox
        self._mailbox_account = mailbox_account
        self._acct = None

    def create_email(self, config=None):
        self._acct = self._mailbox_account
        return {
            "email": self._mailbox_account.email,
            "service_id": getattr(self._mailbox_account, "external_id", ""),
            "token": getattr(self._mailbox_account, "external_id", ""),
        }

    def get_verification_code(self, email=None, email_id=None, timeout=120, pattern=None, otp_sent_at=None):
        acct = self._acct or self._mailbox_account
        return self._mailbox.wait_for_code(acct, keyword="", timeout=timeout, code_pattern=pattern)

    def update_status(self, success, error=None):
        return None

    @property
    def status(self):
        return None
