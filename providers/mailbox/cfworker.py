"""CFWorkerMailbox email provider."""
import random
import string
from datetime import datetime
from email import policy
from email.parser import Parser
from email.utils import getaddresses, parsedate_to_datetime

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


_MAIL_WINDOW = 100


@register_provider("mailbox", "cfworker_admin_api")
class CFWorkerMailbox(BaseMailbox):
    """Cloudflare Worker 鑷缓涓存椂閭鏈嶅姟"""

    @classmethod
    def from_config(cls, config: dict) -> "CFWorkerMailbox":
        return cls(
            api_url=config.get("cfworker_api_url", ""),
            admin_token=config.get("cfworker_admin_token", ""),
            domain=config.get("cfworker_domain", ""),
            fingerprint=config.get("cfworker_fingerprint", ""),
            proxy=config.get("proxy"),
        )

    def __init__(self, api_url: str, admin_token: str = "", domain: str = "",
                 fingerprint: str = "", proxy: str = None):
        self.api = api_url.rstrip("/")
        self.admin_token = admin_token
        self.domain = domain
        self.fingerprint = fingerprint
        self.proxy = {"http": proxy, "https": proxy} if proxy else None

    def _headers(self) -> dict:
        h = {
            "accept": "application/json, text/plain, */*",
            "content-type": "application/json",
            "x-admin-auth": self.admin_token,
        }
        if self.fingerprint:
            h["x-fingerprint"] = self.fingerprint
        return h

    def acquire_mailbox(self) -> MailboxAccount:
        name = "".join(random.choices(string.ascii_lowercase + string.digits, k=10))
        payload = {"enablePrefix": True, "name": name}
        if self.domain:
            payload["domain"] = self.domain
        r = requests.post(f"{self.api}/admin/new_address",
            json=payload, headers=self._headers(),
            proxies=self.proxy, timeout=15)
        r.raise_for_status()
        data = r.json()
        email = data.get("email") or data.get("address")
        if not email:
            raise RuntimeError("CFWorker 鍒嗛厤閭澶辫触锛氭湭杩斿洖閭鍦板潃")
        return MailboxAccount(email=email)

    def _query_mails(self, email: str) -> tuple[list[dict], bool]:
        r = requests.get(f"{self.api}/admin/mails",
            params={"limit": _MAIL_WINDOW, "offset": 0, "address": email},
            headers=self._headers(), proxies=self.proxy, timeout=10)
        r.raise_for_status()
        data = r.json()
        if isinstance(data, dict) and (data.get("success") is False or data.get("error")):
            raise RuntimeError("CFWorker 璇诲彇閭欢澶辫触")
        if isinstance(data, dict) and data.get("success") is False:
            raise RuntimeError("CFWorker 璇诲彇閭欢澶辫触")
        mails = data.get("results") if isinstance(data, dict) else data
        if not isinstance(mails, list):
            raise RuntimeError("CFWorker 璇诲彇閭欢澶辫触锛氭棤鏁堢殑閭欢鍒楄〃鍝嶅簲")
        complete = len(mails) < _MAIL_WINDOW
        if isinstance(data, dict) and data.get("count") is not None:
            try:
                complete = int(data["count"]) <= len(mails)
            except (TypeError, ValueError):
                complete = len(mails) < _MAIL_WINDOW
        return [mail for mail in mails if mail.get("id") not in (None, "")], complete

    @staticmethod
    def _summary(mail: dict, headers) -> MailboxMessageSummary:
        date = mail.get("received_at") or mail.get("created_at") or headers.get("Date")
        try:
            received_at = (datetime.fromisoformat(date).isoformat() if isinstance(date, str)
                           else datetime.fromtimestamp(float(date)).astimezone().isoformat())
        except (TypeError, ValueError):
            try:
                received_at = parsedate_to_datetime(date).isoformat()
            except (TypeError, ValueError):
                received_at = None
        return MailboxMessageSummary(
            id=str(mail["id"]),
            subject=str(mail.get("subject") or headers.get("Subject") or ""),
            sender=str(mail.get("sender") or mail.get("from") or headers.get("From") or mail.get("source") or ""),
            received_at=received_at,
            preview=str(mail.get("preview") or ""),
        )

    def list_messages(self, account: MailboxAccount, *, limit: int = 20,
                      cursor: str | None = None) -> MailboxMessagePage:
        mails, complete = self._query_mails(account.email)
        start = int(cursor or 0)
        end = start + limit
        parser = Parser(policy=policy.default)
        has_more = end < len(mails)
        return MailboxMessagePage(
            items=[self._summary(mail, parser.parsestr(mail.get("raw") or "", headersonly=True))
                   for mail in mails[start:end]],
            has_more=has_more,
            next_cursor=str(end) if has_more else None,
            is_complete=complete,
        )

    def get_message(self, account: MailboxAccount, message_id: str) -> MailboxMessageDetail:
        mails, _ = self._query_mails(account.email)
        for mail in mails:
            if str(mail["id"]) != message_id:
                continue
            message = Parser(policy=policy.default).parsestr(mail.get("raw") or "")
            plain = message.get_body(preferencelist=("plain",))
            markup = message.get_body(preferencelist=("html",))
            recipients = ", ".join(address for _, address in getaddresses([str(message.get("To") or mail.get("to") or "")]))
            return MailboxMessageDetail(
                **vars(self._summary(mail, message)),
                to=recipients,
                body_text=plain.get_content() if plain is not None else "",
                body_html=markup.get_content() if markup is not None else "",
            )
        raise MailboxMessageNotFoundError(message_id)
