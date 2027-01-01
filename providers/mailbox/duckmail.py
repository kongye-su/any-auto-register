"""DuckMailMailbox email provider."""
from datetime import datetime
from urllib.parse import quote

from providers import register_provider
from providers._tls import insecure_request
from providers.mailbox.base import (
    BaseMailbox,
    MailboxAccount,
    MailboxMessageDetail,
    MailboxMessageNotFoundError,
    MailboxMessagePage,
    MailboxMessageSummary,
)


@register_provider("mailbox", "duckmail_api")
class DuckMailMailbox(BaseMailbox):
    """DuckMail 自动生成邮箱（随机创建账号）"""

    @classmethod
    def from_config(cls, config: dict) -> "DuckMailMailbox":
        return cls(
            api_url=config.get("duckmail_api_url", ""),
            provider_url=config.get("duckmail_provider_url", ""),
            bearer=config.get("duckmail_bearer", ""),
            proxy=config.get("proxy"),
        )

    def __init__(self, api_url: str = "",
                 provider_url: str = "",
                 bearer: str = "",
                 proxy: str = None):
        self.api = api_url.rstrip("/")
        self.provider_url = provider_url
        self.bearer = bearer
        self.proxy = {"http": proxy, "https": proxy} if proxy else None

    def acquire_mailbox(self) -> MailboxAccount:
        import random
        import string

        import requests

        username = "".join(random.choices(string.ascii_lowercase + string.digits, k=10))
        password = "Test" + "".join(random.choices(string.digits, k=8)) + "!"
        domain = self.provider_url.replace("https://api.", "").replace("https://", "")
        address = f"{username}@{domain}"
        headers = {
            "authorization": f"Bearer {self.bearer}",
            "content-type": "application/json",
            "x-api-provider-base-url": self.provider_url,
        }
        response = insecure_request(
            requests.post, f"{self.api}/api/mail?endpoint=%2Faccounts",
            json={"address": address, "password": password}, headers=headers, proxies=self.proxy, timeout=15,
        )
        response.raise_for_status()
        address = response.json().get("address") or address
        response = insecure_request(
            requests.post, f"{self.api}/api/mail?endpoint=%2Ftoken",
            json={"address": address, "password": password}, headers=headers, proxies=self.proxy, timeout=15,
        )
        response.raise_for_status()
        token = response.json().get("token")
        if not token:
            raise RuntimeError("DuckMail 登录未返回 token")
        return MailboxAccount(email=address, external_id=token, extra={
            "auth": {"username": address, "password": password},
        })

    def _read(self, account: MailboxAccount, endpoint: str):
        import requests

        if not account.external_id:
            raise RuntimeError("DuckMail 缺少 token")
        return insecure_request(
            requests.get, f"{self.api}/api/mail?endpoint={quote(endpoint, safe='')}",
            headers={"authorization": f"Bearer {account.external_id}", "x-api-provider-base-url": self.provider_url},
            proxies=self.proxy, timeout=10,
        )

    @staticmethod
    def _address(value: str | dict) -> str:
        if isinstance(value, dict):
            return str(value.get("address") or value.get("name") or "")
        return str(value or "")

    @classmethod
    def _summary(cls, message: dict) -> MailboxMessageSummary:
        try:
            date = message.get("createdAt")
            received_at = datetime.fromisoformat(str(date)).isoformat() if date else None
        except ValueError:
            received_at = None
        return MailboxMessageSummary(
            id=str(message.get("id") or message.get("msgid") or ""),
            subject=str(message.get("subject") or ""),
            sender=cls._address(message.get("from") or ""),
            received_at=received_at,
            preview=str(message.get("intro") or message.get("preview") or "")[:240],
        )

    def list_messages(self, account: MailboxAccount, *, limit: int = 20,
                      cursor: str | None = None) -> MailboxMessagePage:
        page, offset = map(int, (cursor or "1:0").split(":"))
        response = self._read(account, f"/messages?page={page}")
        response.raise_for_status()
        data = response.json()
        messages = data["hydra:member"]
        upstream_next = (data.get("hydra:view") or {}).get("hydra:next")
        end = offset + limit
        next_page = None
        if end < len(messages):
            next_page = f"{page}:{end}"
        elif upstream_next:
            next_page = f"{page + 1}:0"
        is_complete = page > 1 or bool(upstream_next) or data.get("hydra:totalItems", len(messages)) <= len(messages)
        return MailboxMessagePage(
            [self._summary(message) for message in messages[offset:end]],
            has_more=next_page is not None, next_cursor=next_page, is_complete=is_complete,
        )

    def get_message(self, account: MailboxAccount, message_id: str) -> MailboxMessageDetail:
        response = self._read(account, f"/messages/{quote(message_id, safe='')}")
        if response.status_code == 404:
            raise MailboxMessageNotFoundError(message_id)
        response.raise_for_status()
        message = response.json()
        if not message:
            raise MailboxMessageNotFoundError(message_id)
        if not isinstance(message, dict) or message.get("error") or message.get("hydra:description"):
            raise RuntimeError("DuckMail 返回无效的邮件详情")
        summary = self._summary(message)
        if summary.id and summary.id != message_id:
            raise MailboxMessageNotFoundError(message_id)
        summary.id = message_id
        recipients = message.get("to") or []
        html = message.get("html") or ""
        return MailboxMessageDetail(
            **vars(summary),
            to=", ".join(map(self._address, recipients)) if isinstance(recipients, list) else self._address(recipients),
            body_text=str(message.get("text") or ""),
            body_html="\n".join(html) if isinstance(html, list) else str(html),
        )
