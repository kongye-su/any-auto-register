"""FreemailMailbox email provider."""
from datetime import datetime
from urllib.parse import quote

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


_MAIL_WINDOW = 50


@register_provider("mailbox", "freemail_api")
class FreemailMailbox(BaseMailbox):
    """Freemail 自建邮箱服务，支持管理员令牌或账号密码。"""

    @classmethod
    def from_config(cls, config: dict) -> "FreemailMailbox":
        return cls(
            api_url=config.get("freemail_api_url", ""),
            admin_token=config.get("freemail_admin_token", ""),
            username=config.get("freemail_username", ""),
            password=config.get("freemail_password", ""),
            proxy=config.get("proxy"),
        )

    def __init__(self, api_url: str, admin_token: str = "",
                 username: str = "", password: str = "",
                 proxy: str = None):
        self.api = api_url.rstrip("/")
        self.admin_token = admin_token.strip()
        self.username = username.strip()
        self.password = password
        self.proxy = {"http": proxy, "https": proxy} if proxy else None
        self._session: requests.Session | None = None

    def _ensure_session(self) -> requests.Session:
        if self._session is not None:
            return self._session
        if not self.api or not (self.admin_token or (self.username and self.password)):
            raise RuntimeError("Freemail 需要服务地址及 admin_token 或 username/password")

        session = requests.Session()
        session.proxies = self.proxy or {}
        if self.admin_token:
            session.headers.update({"Authorization": f"Bearer {self.admin_token}"})
        else:
            response = session.post(f"{self.api}/api/login",
                json={"username": self.username, "password": self.password}, timeout=15)
            try:
                response.raise_for_status()
                if response.json().get("success") is not True:
                    raise RuntimeError("Freemail 登录失败：上游未确认登录成功")
            except Exception as exc:
                raise RuntimeError(f"Freemail 登录失败：HTTP {response.status_code}") from exc
        self._session = session
        return session

    def acquire_mailbox(self) -> MailboxAccount:
        response = self._ensure_session().get(f"{self.api}/api/generate", timeout=15)
        response.raise_for_status()
        email = response.json().get("email")
        if not email:
            raise RuntimeError("Freemail 分配邮箱失败：未返回邮箱地址")
        return MailboxAccount(email=email)

    def _query_emails(self, email: str, limit: int = _MAIL_WINDOW) -> list[dict]:
        response = self._ensure_session().get(
            f"{self.api}/api/emails", params={"mailbox": email, "limit": min(max(limit, 1), _MAIL_WINDOW)}, timeout=10,
        )
        response.raise_for_status()
        mails = response.json()
        if response.headers.get("X-Mailbox-Missing") == "1" or not isinstance(mails, list):
            raise RuntimeError("Freemail 读取邮件失败：邮箱不可用或列表响应无效")
        return [mail for mail in mails if mail.get("id") not in (None, "")]

    @staticmethod
    def _summary(mail: dict) -> MailboxMessageSummary:
        try:
            received_at = datetime.fromisoformat(str(mail.get("received_at"))).isoformat()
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
        start = max(0, int(cursor or 0))
        mails = self._query_emails(account.email, start + limit)
        end = start + limit
        has_more = end < len(mails)
        return MailboxMessagePage(
            items=[self._summary(mail) for mail in mails[start:end]],
            has_more=has_more,
            next_cursor=str(end) if has_more else None,
            is_complete=len(mails) < min(max(start + limit, 1), _MAIL_WINDOW),
        )

    def get_message(self, account: MailboxAccount, message_id: str) -> MailboxMessageDetail:
        for mail in self._query_emails(account.email):
            if str(mail["id"]) != message_id:
                continue
            if not any(key in mail for key in ("text", "content", "body", "html", "html_content")):
                # The detail endpoint takes a global ID, so scope it through the mailbox list first.
                response = self._session.get(f"{self.api}/api/email/{quote(message_id, safe='')}", timeout=10)
                if response.status_code == 404:
                    break
                response.raise_for_status()
                payload = response.json()
                if str(payload.get("id")) != message_id or payload.get("success") is False:
                    raise RuntimeError("Freemail 读取邮件失败：无效的邮件详情响应")
                mail = {**mail, **payload}
            metadata = {"verification_code": mail["verification_code"]} if "verification_code" in mail else {}
            return MailboxMessageDetail(
                **vars(self._summary(mail)),
                to=str(mail.get("to_addrs") or mail.get("to") or ""),
                body_text=str(mail.get("text") or mail.get("content") or mail.get("body") or ""),
                body_html=str(mail.get("html_content") or mail.get("html") or ""),
                metadata=metadata,
            )
        raise MailboxMessageNotFoundError(message_id)

    def get_current_ids(self, account: MailboxAccount) -> set[str]:
        return {str(mail["id"]) for mail in self._query_emails(account.email)}
