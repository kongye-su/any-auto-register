"""TestmailMailbox email provider."""
from datetime import datetime, timezone

from providers import register_provider
from providers.mailbox._utils import normalize_api_base_url
from providers.mailbox.base import (
    BaseMailbox,
    MailboxAccount,
    MailboxMessageDetail,
    MailboxMessageNotFoundError,
    MailboxMessagePage,
    MailboxMessageSummary,
)


@register_provider("mailbox", "testmail_api")
class TestmailMailbox(BaseMailbox):
    """testmail.app 邮箱服务，地址格式为 {namespace}.{tag}@inbox.testmail.app。"""

    @classmethod
    def from_config(cls, config: dict) -> "TestmailMailbox":
        return cls(
            api_url=config.get("testmail_api_url", ""),
            api_key=config.get("testmail_api_key", ""),
            namespace=config.get("testmail_namespace", ""),
            tag_prefix=config.get("testmail_tag_prefix", ""),
            proxy=config.get("proxy"),
        )

    def __init__(
        self,
        api_url: str = "",
        api_key: str = "",
        namespace: str = "",
        tag_prefix: str = "",
        proxy: str = None,
    ):
        self.api = normalize_api_base_url(api_url, default="", label="Testmail API URL")
        self.api_key = str(api_key or "").strip()
        self.namespace = str(namespace or "").strip()
        self.tag_prefix = str(tag_prefix or "").strip().strip(".")
        self.proxy = {"http": proxy, "https": proxy} if proxy else None

    def _assert_ready(self) -> None:
        if not self.api_key:
            raise RuntimeError("Testmail 未配置 API Key")
        if not self.namespace:
            raise RuntimeError("Testmail 未配置 namespace")

    def _build_tag(self) -> str:
        import random
        import string

        suffix = "".join(random.choices(string.ascii_lowercase + string.digits, k=12))
        return f"{self.tag_prefix}.{suffix}" if self.tag_prefix else suffix

    def _query_inbox(self, account: MailboxAccount, *, limit: int, offset: int) -> tuple[list[dict], bool]:
        import requests

        self._assert_ready()
        if not account.external_id:
            raise RuntimeError("Testmail mailbox 缺少 tag")
        params = {
            "apikey": self.api_key,
            "namespace": self.namespace,
            "tag": account.external_id,
            "limit": limit,
        }
        if offset:
            params["offset"] = offset
        started = account.extra.get("metadata", {}).get("created_at_ms")
        if started is not None:
            params["timestamp_from"] = int(started)
        response = requests.get(self.api, params=params, proxies=self.proxy, timeout=15)
        response.raise_for_status()
        payload = response.json()
        if payload.get("result") == "fail":
            raise RuntimeError(f"Testmail 查询失败: {payload.get('message') or response.text}")
        mails = payload["emails"]
        total = payload.get("total")
        has_more = offset + len(mails) < total if total is not None else len(mails) == limit
        return sorted(mails, key=lambda mail: mail.get("timestamp") or 0, reverse=True), has_more

    def acquire_mailbox(self) -> MailboxAccount:
        import time

        self._assert_ready()
        tag = self._build_tag()
        return MailboxAccount(
            email=f"{self.namespace}.{tag}@inbox.testmail.app",
            external_id=tag,
            extra={"metadata": {"created_at_ms": int(time.time() * 1000)}},
        )

    @staticmethod
    def _summary(mail: dict) -> MailboxMessageSummary:
        timestamp = mail.get("timestamp")
        received_at = None
        try:
            if timestamp is not None:
                received_at = datetime.fromtimestamp(int(timestamp) / 1000, timezone.utc).isoformat()
        except (TypeError, ValueError, OverflowError, OSError):
            pass
        return MailboxMessageSummary(
            id=str(mail.get("id") or mail.get("message_id") or
                   f"{mail.get('timestamp', '')}:{mail.get('tag', '')}:{mail.get('subject', '')}"),
            subject=str(mail.get("subject") or ""),
            sender=str(mail.get("from") or ""),
            received_at=received_at,
            preview=str(mail.get("text") or "")[:240],
        )

    def list_messages(self, account: MailboxAccount, *, limit: int = 20,
                      cursor: str | None = None) -> MailboxMessagePage:
        offset = int(cursor or 0)
        mails, has_more = self._query_inbox(account, limit=limit, offset=offset)
        next_cursor = str(offset + len(mails)) if mails and has_more else None
        return MailboxMessagePage(
            [self._summary(mail) for mail in mails], has_more=next_cursor is not None, next_cursor=next_cursor,
        )

    def get_message(self, account: MailboxAccount, message_id: str) -> MailboxMessageDetail:
        offset = 0
        while True:
            mails, has_more = self._query_inbox(account, limit=100, offset=offset)
            for mail in mails:
                summary = self._summary(mail)
                if summary.id == message_id:
                    return MailboxMessageDetail(
                        **vars(summary),
                        to=str(mail.get("to") or ""),
                        body_text=str(mail.get("text") or ""),
                        body_html=str(mail.get("html") or ""),
                    )
            if not mails or not has_more:
                raise MailboxMessageNotFoundError(message_id)
            offset += len(mails)
