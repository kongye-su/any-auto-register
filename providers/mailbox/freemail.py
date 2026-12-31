"""FreemailMailbox email provider."""
from providers.mailbox.base import BaseMailbox, MailboxAccount
from providers import register_provider


@register_provider("mailbox", "freemail_api")
class FreemailMailbox(BaseMailbox):
    """
    Freemail 自建邮箱服务（基于 Cloudflare Worker）
    项目: https://github.com/idinging/freemail
    支持管理员令牌或账号密码两种认证方式
    """

    def _extract_code(self, text: str, code_pattern: str) -> str:
        lines = text.rsplit(" ", 1)
        code = lines[-1] if lines[-1].isdigit() and lines[-1] != "None" else ""
        return code or super()._extract_code(text, code_pattern)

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
        self.admin_token = admin_token
        self.username = username
        self.password = password
        self.proxy = {"http": proxy, "https": proxy} if proxy else None
        self._session = None
        self._email = None

    def _get_session(self):
        import requests
        s = requests.Session()
        s.proxies = self.proxy
        if self.admin_token:
            s.headers.update({"Authorization": f"Bearer {self.admin_token}"})
        elif self.username and self.password:
            s.post(f"{self.api}/api/login",
                json={"username": self.username, "password": self.password},
                timeout=15)
        self._session = s
        return s

    def get_email(self) -> MailboxAccount:
        if not self._session:
            self._get_session()
        import requests
        r = self._session.get(f"{self.api}/api/generate", timeout=15)
        data = r.json()
        email = data.get("email", "")
        self._email = email
        print(f"[Freemail] 生成邮箱: {email}")
        provider_account = {
            "provider_type": "mailbox",
            "provider_name": "freemail",
            "login_identifier": self.username or email,
            "display_name": self.username or email,
            "credentials": {},
            "metadata": {
                "api_url": self.api,
                "auth_mode": "admin_token" if self.admin_token else "username_password",
            },
        }
        if self.admin_token:
            provider_account["credentials"]["admin_token"] = self.admin_token
        if self.username:
            provider_account["credentials"]["username"] = self.username
        if self.password:
            provider_account["credentials"]["password"] = self.password
        return MailboxAccount(
            email=email,
            account_id=email,
            extra={
                "provider_account": provider_account,
                "provider_resource": {
                    "provider_type": "mailbox",
                    "provider_name": "freemail",
                    "resource_type": "mailbox",
                    "resource_identifier": email,
                    "handle": email,
                    "display_name": email,
                    "metadata": {
                        "email": email,
                        "api_url": self.api,
                    },
                },
            },
        )

    def get_current_ids(self, account: MailboxAccount) -> set:
        try:
            r = self._session.get(f"{self.api}/api/emails",
                params={"mailbox": account.email, "limit": 50}, timeout=10)
            return {str(m["id"]) for m in r.json() if "id" in m}
        except Exception:
            return set()

    def _fetch_messages(self, account: MailboxAccount) -> list[tuple[str, str]]:
        response = self._session.get(
            f"{self.api}/api/emails", params={"mailbox": account.email, "limit": 20}, timeout=10,
        )
        messages = []
        for message in response.json():
            message_id = str(message.get("id", ""))
            if not message_id:
                continue
            code = str(message.get("verification_code") or "")
            text = " ".join(str(message.get(key) or "") for key in ("preview", "subject", "html", "text", "content", "body"))
            messages.append((message_id, f"{text} {code}"))
        return messages
