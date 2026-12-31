"""AitreMailbox email provider."""
from providers.mailbox.base import BaseMailbox, MailboxAccount
from providers import register_provider

DEFAULT_AITRE_API_URL = "https://mail.aitre.cc/api/tempmail"


@register_provider("mailbox", "aitre_api")
class AitreMailbox(BaseMailbox):
    """mail.aitre.cc 临时邮箱"""

    @classmethod
    def from_config(cls, config: dict) -> "AitreMailbox":
        return cls(email=config.get("aitre_email", ""), api_url=config.get("aitre_api_url", ""))

    def __init__(self, email: str, api_url: str = ""):
        self._email = email
        self.api = (api_url or DEFAULT_AITRE_API_URL).rstrip("/")
        self._last_check = None

    def get_email(self) -> MailboxAccount:
        return MailboxAccount(email=self._email)

    def get_current_ids(self, account: MailboxAccount) -> set:
        import requests
        try:
            r = requests.get(f"{self.api}/emails", params={"email": account.email}, timeout=10)
            emails = r.json().get("emails", [])
            return {str(m["id"]) for m in emails if "id" in m}
        except Exception:
            return set()

    def _fetch_messages(self, account: MailboxAccount) -> list[tuple[str, str]]:
        import requests

        params = {"email": account.email}
        if self._last_check:
            params["lastCheck"] = self._last_check
        response = requests.get(f"{self.api}/poll", params=params, timeout=10)
        data = response.json()
        self._last_check = data.get("lastChecked")
        if not data.get("count", 0):
            return []
        response = requests.get(f"{self.api}/emails", params={"email": account.email}, timeout=10)
        return [
            (str(mail.get("id", "")), f"{mail.get('preview', '')} {mail.get('content', '')}")
            for mail in response.json().get("emails", []) if mail.get("id")
        ]
