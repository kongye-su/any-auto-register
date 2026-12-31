"""CFWorkerMailbox email provider."""
from providers.mailbox.base import BaseMailbox, MailboxAccount
from providers import register_provider


@register_provider("mailbox", "cfworker_admin_api")
class CFWorkerMailbox(BaseMailbox):
    """Cloudflare Worker 自建临时邮箱服务"""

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
        self._token = None

    def _headers(self) -> dict:
        h = {
            "accept": "application/json, text/plain, */*",
            "content-type": "application/json",
            "x-admin-auth": self.admin_token,
        }
        if self.fingerprint:
            h["x-fingerprint"] = self.fingerprint
        return h

    def get_email(self) -> MailboxAccount:
        import requests, random, string
        name = "".join(random.choices(string.ascii_lowercase + string.digits, k=10))
        payload = {"enablePrefix": True, "name": name}
        if self.domain:
            payload["domain"] = self.domain
        r = requests.post(f"{self.api}/admin/new_address",
            json=payload, headers=self._headers(),
            proxies=self.proxy, timeout=15)
        print(f"[CFWorker] new_address status={r.status_code} resp={r.text[:200]}")
        data = r.json()
        email = data.get("email", data.get("address", ""))
        token = data.get("token", data.get("jwt", ""))
        self._token = token
        print(f"[CFWorker] 生成邮箱: {email} token={token[:40] if token else 'NONE'}...")
        return MailboxAccount(
            email=email,
            account_id=token,
            extra={
                "provider_resource": {
                    "provider_type": "mailbox",
                    "provider_name": "cfworker",
                    "resource_type": "mailbox",
                    "resource_identifier": token or email,
                    "handle": email,
                    "display_name": email,
                    "metadata": {
                        "email": email,
                        "token": token,
                        "api_url": self.api,
                        "domain": self.domain,
                    },
                },
            },
        )

    def _get_mails(self, email: str) -> list:
        import requests
        r = requests.get(f"{self.api}/admin/mails",
            params={"limit": 20, "offset": 0, "address": email},
            headers=self._headers(), proxies=self.proxy, timeout=10)
        data = r.json()
        return data.get("results", data) if isinstance(data, dict) else data

    def get_current_ids(self, account: MailboxAccount) -> set:
        try:
            mails = self._get_mails(account.email)
            return {str(m.get("id", "")) for m in mails}
        except Exception:
            return set()

    def _fetch_messages(self, account: MailboxAccount) -> list[tuple[str, str]]:
        import re

        messages = []
        for mail in sorted(self._get_mails(account.email), key=lambda item: item.get("id", 0), reverse=True):
            message_id = str(mail.get("id", ""))
            raw = str(mail.get("raw", ""))
            body_start = raw.find("\r\n\r\n")
            text = raw[body_start:] if body_start != -1 else raw
            text = re.sub(r'<span[^>]*>\s*(\d{6})\s*</span>', r"\1", text)
            text = re.sub(r'm=\+\d+\.\d+|\bt=\d+\b', "", text)
            if message_id:
                messages.append((message_id, text))
        return messages
