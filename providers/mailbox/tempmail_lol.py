"""TempMailLolMailbox email provider."""
from providers.mailbox.base import BaseMailbox, MailboxAccount
from providers import register_provider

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
        self._token = None
        self._email = None

    def get_email(self) -> MailboxAccount:
        import requests
        r = requests.post(f"{self.api}/inbox/create",
            json={},
            proxies=self.proxy, timeout=15)
        data = r.json()
        self._email = data.get("address") or data.get("email", "")
        self._token = data.get("token", "")
        return MailboxAccount(
            email=self._email,
            account_id=self._token,
            extra={
                "provider_resource": {
                    "provider_type": "mailbox",
                    "provider_name": "tempmail_lol",
                    "resource_type": "mailbox",
                    "resource_identifier": self._token,
                    "handle": self._email,
                    "display_name": self._email,
                    "metadata": {
                        "email": self._email,
                        "token": self._token,
                    },
                },
            },
        )

    def get_current_ids(self, account: MailboxAccount) -> set:
        import requests
        try:
            r = requests.get(f"{self.api}/inbox",
                params={"token": account.account_id},
                proxies=self.proxy, timeout=10)
            return {str(m["id"]) for m in r.json().get("emails", [])}
        except Exception:
            return set()

    def _fetch_messages(self, account: MailboxAccount) -> list[tuple[str, str]]:
        import requests

        response = requests.get(f"{self.api}/inbox", params={"token": account.account_id}, proxies=self.proxy, timeout=10)
        messages = response.json().get("emails", [])
        return [
            (str(mail.get("id", "")), " ".join(str(mail.get(key) or "") for key in ("subject", "body", "html")))
            for mail in sorted(messages, key=lambda item: item.get("date", 0), reverse=True) if mail.get("id")
        ]
