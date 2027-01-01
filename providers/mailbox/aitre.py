"""AitreMailbox email provider."""
from datetime import datetime

import requests

from providers import register_provider
from providers.mailbox.base import (
    BaseMailbox,
    MailboxAccount,
    MailboxMessageDetail,
    MailboxMessageNotFoundError,
    MailboxMessagePage,
    MailboxMessageSummary,
)

DEFAULT_AITRE_API_URL = "https://mail.aitre.cc/api/tempmail"


@register_provider("mailbox", "aitre_api")
class AitreMailbox(BaseMailbox):
    """mail.aitre.cc 临时邮箱"""

    @classmethod
    def from_config(cls, config: dict) -> "AitreMailbox":
        return cls(email=config.get("aitre_email", ""), api_url=config.get("aitre_api_url", ""))

    def __init__(self, email: str, api_url: str = ""):
        self._email = email
        self.api = (api_url or DEFAULT_AITRE_API_URL).rstrip("/")

    def acquire_mailbox(self) -> MailboxAccount:
        return MailboxAccount(email=self._email)

    def _query_emails(self, email: str) -> list[dict]:
        response = requests.get(f"{self.api}/emails", params={"email": email}, timeout=10)
        response.raise_for_status()
        data = response.json()
        if not isinstance(data, dict) or data.get("success") is False or data.get("error") or not isinstance(data.get("emails"), list):
            raise RuntimeError("Aitre 读取邮件失败：无效的邮件列表响应")
        return [mail for mail in data["emails"] if mail.get("id") not in (None, "")]

    @staticmethod
    def _summary(mail: dict) -> MailboxMessageSummary:
        received_at = mail.get("received_at") or mail.get("receivedAt") or mail.get("date")
        try:
            received_at = datetime.fromisoformat(str(received_at)).isoformat()
        except (TypeError, ValueError):
            received_at = None
        return MailboxMessageSummary(
            id=str(mail["id"]),
            subject=str(mail.get("subject") or ""),
            sender=str(mail.get("sender") or mail.get("from") or ""),
            received_at=received_at,
            preview=str(mail.get("preview") or ""),
        )

    def list_messages(self, account: MailboxAccount, *, limit: int = 20,
                      cursor: str | None = None) -> MailboxMessagePage:
        mails = self._query_emails(account.email)
        start = max(0, int(cursor or 0))
        end = start + limit
        has_more = end < len(mails)
        return MailboxMessagePage(
            items=[self._summary(mail) for mail in mails[start:end]],
            has_more=has_more,
            next_cursor=str(end) if has_more else None,
        )

    def get_message(self, account: MailboxAccount, message_id: str) -> MailboxMessageDetail:
        for mail in self._query_emails(account.email):
            if str(mail["id"]) == message_id:
                return MailboxMessageDetail(
                    **vars(self._summary(mail)),
                    to=str(mail.get("to") or ""),
                    body_text=str(mail.get("text") or mail.get("content") or ""),
                    body_html=str(mail.get("html") or ""),
                )
        raise MailboxMessageNotFoundError(message_id)

    def get_current_ids(self, account: MailboxAccount) -> set[str]:
        return {str(mail["id"]) for mail in self._query_emails(account.email)}
