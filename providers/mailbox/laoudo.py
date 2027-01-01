"""LaoudoMailbox email provider."""
from providers.mailbox.base import (
    BaseMailbox, MailboxAccount, MailboxMessageDetail, MailboxMessageNotFoundError,
    MailboxMessagePage, MailboxMessageSummary,
)
from providers import register_provider
DEFAULT_LAOUDO_API_URL = "https://laoudo.com/api/email"


@register_provider("mailbox", "laoudo_api")
class LaoudoMailbox(BaseMailbox):
    """laoudo.com 邮箱服务"""
    supports_fallback = False
    default_keyword = "trae"
    code_pattern = r'(?<!#)(?<!\d)(\d{6})(?!\d)'

    @classmethod
    def from_config(cls, config: dict) -> "LaoudoMailbox":
        return cls(
            auth_token=config.get("laoudo_auth", ""),
            email=config.get("laoudo_email", ""),
            external_id=config.get("laoudo_account_id", ""),
        )

    def __init__(self, auth_token: str, email: str, external_id: str, api_url: str = ""):
        self.auth = auth_token
        self._email = email
        self._external_id = external_id
        self.api = (api_url or DEFAULT_LAOUDO_API_URL).rstrip("/")
        self._ua = "Mozilla/5.0"

    def acquire_mailbox(self) -> MailboxAccount:
        return MailboxAccount(email=self._email, external_id=self._external_id)

    def _read_mailbox(self, account: MailboxAccount) -> list[dict]:
        from curl_cffi import requests as curl_requests

        response = curl_requests.get(
            f"{self.api}/list",
            params={"accountId": account.external_id, "allReceive": 0,
                    "emailId": 0, "timeSort": 1, "size": 50, "type": 0},
            headers={"authorization": self.auth, "user-agent": self._ua},
            timeout=15, impersonate="chrome131",
        )
        response.raise_for_status()
        if not 200 <= response.status_code < 300:
            raise RuntimeError(f"Laoudo mailbox read failed (HTTP {response.status_code})")
        mails = response.json()["data"].get("list")
        if mails is not None and not isinstance(mails, list):
            raise RuntimeError("Laoudo mailbox response must contain a message list")
        return mails or []

    @staticmethod
    def _summary(mail: dict) -> dict:
        return {
            "id": str(mail.get("id") or mail.get("emailId") or ""),
            "subject": mail.get("subject") or "",
            "sender": mail.get("sender") or mail.get("from") or "",
            "received_at": mail.get("received_at") or mail.get("createdAt"),
            "preview": mail.get("preview") or "",
        }

    def list_messages(self, account: MailboxAccount, *, limit: int = 20,
                      cursor: str | None = None) -> MailboxMessagePage:
        mails = self._read_mailbox(account)
        summaries = [self._summary(mail) for mail in mails if mail.get("id") or mail.get("emailId")]
        start = int(cursor or 0)
        end = start + limit
        has_more = end < len(summaries)
        return MailboxMessagePage(
            items=[MailboxMessageSummary(**summary) for summary in summaries[start:end]],
            has_more=has_more, next_cursor=str(end) if has_more else None,
            is_complete=len(mails) < 50,
        )

    def get_message(self, account: MailboxAccount, message_id: str) -> MailboxMessageDetail:
        for mail in self._read_mailbox(account):
            summary = self._summary(mail)
            if summary["id"] and summary["id"] == message_id:
                return MailboxMessageDetail(
                    **summary,
                    to=mail.get("to") or "",
                    body_text=mail.get("body_text") or mail.get("text") or mail.get("content") or "",
                    body_html=mail.get("body_html") or mail.get("html") or "",
                )
        raise MailboxMessageNotFoundError(message_id)
