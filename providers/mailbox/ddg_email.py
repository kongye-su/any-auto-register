"""DDGEmailMailbox email provider."""
import re

from providers.mailbox.base import BaseMailbox, MailboxAccount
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
        self._imap_baseline = None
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

    def get_email(self) -> MailboxAccount:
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
        return MailboxAccount(
            email=email,
            account_id=address,
            extra={
                "provider_resource": {
                    "provider_type": "mailbox",
                    "provider_name": "ddg_email",
                    "resource_type": "mailbox",
                    "resource_identifier": address,
                    "handle": email,
                    "display_name": email,
                },
            },
        )

    def get_current_ids(self, account: MailboxAccount) -> set:
        if self.use_cfworker and self._cfworker:
            return self._cfworker.get_current_ids(self._cfworker_account())
        return set()

    def _cfworker_account(self) -> MailboxAccount:
        return MailboxAccount(email=self.cfworker_email, account_id="")

    def wait_for_code(self, account: MailboxAccount, keyword: str = "",
                      timeout: int = 120, before_ids: set = None,
                      code_pattern: str = None) -> str:
        if self.use_cfworker and self._cfworker:
            return self._cfworker.wait_for_code(
                self._cfworker_account(), keyword, timeout, before_ids, code_pattern,
            )
        return super().wait_for_code(account, keyword, timeout, before_ids, code_pattern)

    def _iter_new_messages(self, account: MailboxAccount, seen: set[str], keyword: str = ""):
        if self.use_cfworker and self._cfworker:
            for message_id, text in self._cfworker._fetch_messages(self._cfworker_account()):
                if message_id and message_id not in seen:
                    seen.add(message_id)
                    yield message_id, text
            return

        import imaplib
        import email as email_lib

        if not self.imap_user or not self.imap_pass:
            raise RuntimeError("DDG Email 未配置 IMAP（ddg_imap_user / ddg_imap_pass），无法读取邮件")
        connection = imaplib.IMAP4_SSL(self.imap_host, 993, timeout=10)
        try:
            if any(host in self.imap_host for host in ("163.com", "126.com", "yeah.net")):
                imaplib.Commands["ID"] = ("NONAUTH", "AUTH", "SELECTED")
                connection._simple_command("ID", '("name" "IMAPClient" "version" "1.0")')
            connection.login(self.imap_user, self.imap_pass)
            connection.select("INBOX", readonly=True)
            _, response = connection.search(None, "ALL")
            ids = response[0].split() if response and response[0] else []
            if self._imap_baseline is None:
                self._imap_baseline = set(ids)
                return
            for message_id in reversed(ids[-30:]):
                key = message_id.decode()
                if key in seen or message_id in self._imap_baseline:
                    continue
                seen.add(key)
                _, data = connection.fetch(message_id, "(RFC822)")
                if not data or not data[0]:
                    continue
                message = email_lib.message_from_bytes(data[0][1])
                to_addr = str(message.get("To", "") or "").lower()
                from_addr = str(message.get("From", "") or "").lower()
                if account.email.lower() not in to_addr and "openai" not in from_addr and "noreply" not in from_addr:
                    continue
                parts = [str(message.get("Subject", "") or "")]
                for part in message.walk() if message.is_multipart() else [message]:
                    if part.get_content_type() not in ("text/plain", "text/html"):
                        continue
                    payload = part.get_payload(decode=True)
                    if payload:
                        parts.append(payload.decode(part.get_content_charset() or "utf-8", errors="replace"))
                text = " ".join(parts)
                text = re.sub(r'<style[^>]*>.*?</style>|<script[^>]*>.*?</script>', "", text, flags=re.DOTALL | re.IGNORECASE)
                yield key, re.sub(r"<[^>]+>", " ", text)
        finally:
            try:
                connection.logout()
            except Exception:
                pass
