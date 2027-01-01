"""TempMailLolMailbox email provider."""
from datetime import datetime, timezone

from providers import register_provider
from providers.mailbox.base import (
    BaseMailbox,
    MailboxAccount,
    MailboxMessageDetail,
    MailboxMessageNotFoundError,
    MailboxMessagePage,
    MailboxMessageSummary,
)

DEFAULT_TEMPMAIL_LOL_API_URL = "https://api.tempmail.lol/v2"


@register_provider("mailbox", "tempmail_lol_api")
class TempMailLolMailbox(BaseMailbox):
    """tempmail.lol 免费临时邮箱（无需注册，自动生成）"""

    @classmethod
    def from_config(cls, config: dict) -> "TempMailLolMailbox":
        return cls(proxy=config.get("proxy"))

    def __init__(self, proxy: str = None, api_url: str = ""):
        self.api = (api_url or DEFAULT_TEMPMAIL_LOL_API_URL).rstrip("/")
        self.proxy = {"http": proxy, "https": proxy} if proxy else None

    def acquire_mailbox(self) -> MailboxAccount:
        import requests

        response = requests.post(f"{self.api}/inbox/create", json={}, proxies=self.proxy, timeout=15)
        response.raise_for_status()
        data = response.json()
        email = data.get("address") or data.get("email")
        token = data.get("token")
        if not email or not token:
            raise RuntimeError("TempMail LOL 创建邮箱失败")
        return MailboxAccount(email=email, external_id=token)

    def _read_inbox(self, account: MailboxAccount) -> list[dict]:
        import requests

        if not account.external_id:
            raise RuntimeError("TempMail LOL 缺少 token")
        response = requests.get(
            f"{self.api}/inbox", params={"token": account.external_id}, proxies=self.proxy, timeout=10,
        )
        response.raise_for_status()
        data = response.json()
        if data.get("expired"):
            raise RuntimeError("TempMail LOL 邮箱已过期")
        emails = data.get("emails")
        if data.get("error") or not isinstance(emails, list):
            raise RuntimeError("TempMail LOL 邮箱读取失败")
        return emails

    @staticmethod
    def _summary(mail: dict) -> MailboxMessageSummary:
        date = mail.get("date")
        try:
            if isinstance(date, (int, float)):
                seconds = date / 1000 if abs(date) >= 100_000_000_000 else date
                received_at = datetime.fromtimestamp(seconds, timezone.utc).isoformat()
            else:
                received_at = datetime.fromisoformat(date).isoformat() if date else None
        except (ValueError, OverflowError, OSError):
            received_at = None
        return MailboxMessageSummary(
            id=str(mail["id"]),
            subject=str(mail.get("subject") or ""),
            sender=str(mail.get("from") or ""),
            received_at=received_at,
            preview=str(mail.get("preview") or mail.get("body") or "")[:240],
        )

    def list_messages(self, account: MailboxAccount, *, limit: int = 20,
                      cursor: str | None = None) -> MailboxMessagePage:
        items = [self._summary(mail) for mail in self._read_inbox(account) if mail.get("id")]
        items.sort(key=lambda item: item.received_at or "", reverse=True)
        offset = int(cursor or 0)
        end = offset + limit
        has_more = end < len(items)
        return MailboxMessagePage(items[offset:end], has_more, str(end) if has_more else None)

    def get_message(self, account: MailboxAccount, message_id: str) -> MailboxMessageDetail:
        for mail in self._read_inbox(account):
            if mail.get("id") and str(mail["id"]) == message_id:
                return MailboxMessageDetail(
                    **vars(self._summary(mail)),
                    to=str(mail.get("to") or ""),
                    body_text=str(mail.get("body") or ""),
                    body_html=str(mail.get("html") or ""),
                )
        raise MailboxMessageNotFoundError(message_id)
