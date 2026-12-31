"""LaoudoMailbox email provider."""
from providers.mailbox.base import BaseMailbox, MailboxAccount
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
            account_id=config.get("laoudo_account_id", ""),
        )

    def __init__(self, auth_token: str, email: str, account_id: str, api_url: str = ""):
        self.auth = auth_token
        self._email = email
        self._account_id = account_id
        self.api = (api_url or DEFAULT_LAOUDO_API_URL).rstrip("/")
        self._ua = "Mozilla/5.0"

    def get_email(self) -> MailboxAccount:
        return MailboxAccount(
            email=self._email,
            account_id=self._account_id,
            extra={
                "provider_account": {
                    "provider_type": "mailbox",
                    "provider_name": "laoudo",
                    "login_identifier": self._email,
                    "display_name": self._email,
                    "credentials": {
                        "authorization": self.auth,
                    },
                    "metadata": {
                        "account_id": self._account_id,
                        "email": self._email,
                    },
                },
                "provider_resource": {
                    "provider_type": "mailbox",
                    "provider_name": "laoudo",
                    "resource_type": "mailbox",
                    "resource_identifier": self._account_id,
                    "handle": self._email,
                    "display_name": self._email,
                    "metadata": {
                        "account_id": self._account_id,
                        "email": self._email,
                    },
                },
            },
        )

    def get_current_ids(self, account: MailboxAccount) -> set:
        from curl_cffi import requests as curl_requests
        try:
            r = curl_requests.get(
                f"{self.api}/list",
                params={"accountId": account.account_id, "allReceive": 0,
                        "emailId": 0, "timeSort": 1, "size": 50, "type": 0},
                headers={"authorization": self.auth, "user-agent": self._ua},
                timeout=15, impersonate="chrome131"
            )
            if r.status_code == 200:
                mails = r.json().get("data", {}).get("list", []) or []
                return {m.get("id") or m.get("emailId") for m in mails if m.get("id") or m.get("emailId")}
        except Exception:
            pass
        return set()

    def _fetch_messages(self, account: MailboxAccount) -> list[tuple[str, str]]:
        from curl_cffi import requests as curl_requests

        response = curl_requests.get(
            f"{self.api}/list",
            params={"accountId": account.account_id, "allReceive": 0,
                    "emailId": 0, "timeSort": 1, "size": 50, "type": 0},
            headers={"authorization": self.auth, "user-agent": self._ua},
            timeout=15, impersonate="chrome131",
        )
        if response.status_code != 200:
            return []
        mails = response.json().get("data", {}).get("list", []) or []
        return [
            (str(mail.get("id") or mail.get("emailId")),
             f"{mail.get('subject', '')} {mail.get('content') or mail.get('html') or ''}")
            for mail in mails if mail.get("id") or mail.get("emailId")
        ]
