"""DDGEmailMailbox email provider."""
import imaplib
from contextlib import contextmanager
from email import policy
from email.parser import BytesParser
from email.utils import parsedate_to_datetime

from providers.mailbox.base import (
    BaseMailbox, MailboxAccount, MailboxMessageDetail, MailboxMessageNotFoundError,
    MailboxMessagePage, MailboxMessageSummary,
)
from providers._tls import insecure_request
from providers.mailbox.cfworker import CFWorkerMailbox
from providers import register_provider


@register_provider("mailbox", "ddg_email")
class DDGEmailMailbox(BaseMailbox):
    """DuckDuckGo Email Protection — 生成 @duck.com 私密别名，通过 IMAP 从转发邮箱读取验证码"""

    DDG_API = "https://quack.duckduckgo.com/api/email/addresses"

    # 常见邮箱 IMAP 地址自动匹配
    _IMAP_HOSTS = {
        "163.com": "imap.163.com",
        "126.com": "imap.126.com",
        "qq.com": "imap.qq.com",
        "gmail.com": "imap.gmail.com",
        "outlook.com": "imap-mail.outlook.com",
        "hotmail.com": "imap-mail.outlook.com",
        "yahoo.com": "imap.mail.yahoo.com",
    }

    @classmethod
    def from_config(cls, config: dict) -> "DDGEmailMailbox":
        return cls(
            bearer=config.get("ddg_bearer", ""),
            imap_host=config.get("ddg_imap_host", ""),
            imap_user=config.get("ddg_imap_user", ""),
            imap_pass=config.get("ddg_imap_pass", ""),
            use_cfworker=config.get("ddg_use_cfworker", "") == "true",
            cfworker_api_url=config.get("ddg_cfworker_api_url", ""),
            cfworker_admin_token=config.get("ddg_cfworker_admin_token", ""),
            cfworker_email=config.get("ddg_cfworker_email", ""),
            proxy=config.get("proxy"),
        )

    def __init__(self, bearer: str = "", imap_host: str = "",
                 imap_user: str = "", imap_pass: str = "", proxy: str = None,
                 use_cfworker: bool = False, cfworker_api_url: str = "",
                 cfworker_admin_token: str = "", cfworker_email: str = ""):
        self.bearer = bearer
        self.imap_host = imap_host
        self.imap_user = imap_user
        self.imap_pass = imap_pass
        self.proxy = {"http": proxy, "https": proxy} if proxy else None

        # 自动推断 IMAP host
        if not self.imap_host and self.imap_user and "@" in self.imap_user:
            domain = self.imap_user.split("@", 1)[1].lower()
            self.imap_host = self._IMAP_HOSTS.get(domain, f"imap.{domain}")

        # CF Worker 模式：通过自建 Cloudflare Worker 读取转发到落地邮箱的验证码
        # （DDG 别名邮件转发到 cfworker_email，再由 CF Worker API 取码，替代 IMAP）
        self.use_cfworker = bool(use_cfworker)
        self.cfworker_email = cfworker_email or ""
        self._cfworker = None
        if self.use_cfworker:
            if not cfworker_api_url:
                raise RuntimeError("DDG Email 已启用 CF Worker 邮箱，但未配置 CF Worker API 地址")
            if not self.cfworker_email:
                raise RuntimeError("DDG Email 已启用 CF Worker 邮箱，但未配置 CF Worker 邮箱地址")
            self._cfworker = CFWorkerMailbox(
                api_url=cfworker_api_url,
                admin_token=cfworker_admin_token,
                domain="",
                fingerprint="",
                proxy=proxy,
            )
            print(f"[DDG Email] CF Worker 模式已启用，落地邮箱: {self.cfworker_email or '(未配置)'}")

    def _headers(self) -> dict:
        return {
            "authorization": f"Bearer {self.bearer}",
            "origin": "https://duckduckgo.com",
            "referer": "https://duckduckgo.com/",
        }

    def acquire_mailbox(self) -> MailboxAccount:
        import requests
        r = insecure_request(
            requests.post, self.DDG_API,
            headers=self._headers(),
            proxies=self.proxy,
            timeout=15,
        )
        r.raise_for_status()
        data = r.json()
        address = data.get("address", "")
        if not address:
            raise RuntimeError(f"DDG Email 创建别名失败: {r.text[:200]}")
        email = f"{address}@duck.com"
        print(f"[DDG Email] 创建别名: {email}")
        return MailboxAccount(email=email, external_id=address)

    def _cfworker_account(self) -> MailboxAccount:
        return MailboxAccount(email=self.cfworker_email, external_id="")

    def get_current_ids(self, account: MailboxAccount) -> set[str]:
        if self._cfworker is not None:
            return self._cfworker.get_current_ids(self._cfworker_account())
        return super().get_current_ids(account)

    def wait_for_code(self, account: MailboxAccount, keyword: str = "",
                      timeout: int = 120, before_ids: set[str] | None = None,
                      code_pattern: str | None = None) -> str:
        if self._cfworker is not None:
            return self._cfworker.wait_for_code(
                self._cfworker_account(), keyword, timeout, before_ids, code_pattern,
            )
        return super().wait_for_code(account, keyword, timeout, before_ids, code_pattern)

    def wait_for_link(self, account: MailboxAccount, keyword: str = "",
                      timeout: int = 120, before_ids: set[str] | None = None) -> str:
        if self._cfworker is not None:
            return self._cfworker.wait_for_link(self._cfworker_account(), keyword, timeout, before_ids)
        return super().wait_for_link(account, keyword, timeout, before_ids)

    @contextmanager
    def _imap_inbox(self):
        if not (self.imap_host and self.imap_user and self.imap_pass):
            raise RuntimeError("DDG Email requires IMAP host, username and password to read mail")
        with imaplib.IMAP4_SSL(self.imap_host, 993, timeout=10) as connection:
            if any(host in self.imap_host for host in ("163.com", "126.com", "yeah.net")):
                imaplib.Commands["ID"] = ("NONAUTH", "AUTH", "SELECTED")
                connection._simple_command("ID", '("name" "IMAPClient" "version" "1.0")')
            connection.login(self.imap_user, self.imap_pass)
            status, _ = connection.select("INBOX", readonly=True)
            if status != "OK":
                raise RuntimeError(f"DDG Email IMAP could not select INBOX: {status}")
            yield connection

    @staticmethod
    def _imap_message(connection, uid: str, section: str):
        status, data = connection.uid("FETCH", uid, f"(BODY.PEEK[{section}])")
        if status != "OK":
            raise RuntimeError(f"DDG Email IMAP FETCH failed: {status}")
        for item in data or ():
            if isinstance(item, tuple) and isinstance(item[1], bytes):
                return BytesParser(policy=policy.default).parsebytes(item[1])
        return None

    @staticmethod
    def _is_recipient(message, account: MailboxAccount) -> bool:
        return any(
            address.addr_spec.casefold() == account.email.casefold()
            for header in message.get_all("To", []) for address in header.addresses
        )

    @staticmethod
    def _summary(uid: str, message) -> dict:
        received_at = None
        if date := message.get("Date"):
            try:
                received_at = parsedate_to_datetime(str(date)).isoformat()
            except ValueError:
                pass
        return {
            "id": uid, "subject": str(message.get("Subject", "")),
            "sender": str(message.get("From", "")), "received_at": received_at,
        }

    def list_messages(self, account: MailboxAccount, *, limit: int = 20,
                      cursor: str | None = None) -> MailboxMessagePage:
        if self._cfworker is not None:
            return self._cfworker.list_messages(self._cfworker_account(), limit=limit, cursor=cursor)

        before_uid = int(cursor) if cursor is not None else None
        items = []
        with self._imap_inbox() as connection:
            status, data = connection.uid("SEARCH", None, "ALL")
            if status != "OK":
                raise RuntimeError(f"DDG Email IMAP SEARCH failed: {status}")
            uids = (data[0] or b"").split() if data else []
            for uid in reversed(uids):
                if before_uid is not None and int(uid) >= before_uid:
                    continue
                key = uid.decode("ascii")
                message = self._imap_message(connection, key, "HEADER.FIELDS (TO FROM SUBJECT DATE)")
                if message is not None and self._is_recipient(message, account):
                    if len(items) == limit:
                        return MailboxMessagePage(items=items, has_more=True, next_cursor=items[-1].id)
                    items.append(MailboxMessageSummary(**self._summary(key, message)))
        return MailboxMessagePage(items=items)

    def get_message(self, account: MailboxAccount, message_id: str) -> MailboxMessageDetail:
        if self._cfworker is not None:
            return self._cfworker.get_message(self._cfworker_account(), message_id)

        with self._imap_inbox() as connection:
            if not (message_id.isascii() and message_id.isdecimal() and int(message_id) > 0):
                raise MailboxMessageNotFoundError(message_id)
            message = self._imap_message(connection, message_id, "")
        if message is None or not self._is_recipient(message, account):
            raise MailboxMessageNotFoundError(message_id)
        text = message.get_body(preferencelist=("plain",))
        html = message.get_body(preferencelist=("html",))
        return MailboxMessageDetail(
            **self._summary(message_id, message), to=str(message.get("To", "")),
            body_text=text.get_content() if text else "", body_html=html.get_content() if html else "",
        )
