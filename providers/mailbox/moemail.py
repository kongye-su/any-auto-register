"""MoeMailMailbox email provider."""
from urllib.parse import urlencode, urlparse

from providers.mailbox.base import (
    BaseMailbox, MailboxAccount, MailboxMessageDetail, MailboxMessageNotFoundError,
    MailboxMessagePage, MailboxMessageSummary,
)
from providers._tls import mark_session_insecure, suppress_insecure_request_warning
from providers.mailbox._utils import normalize_api_base_url
from providers import register_provider


@register_provider("mailbox", "moemail_api")
class MoeMailMailbox(BaseMailbox):
    """MoeMail (sall.cc) 邮箱服务 - 自动注册账号并生成临时邮箱"""

    @classmethod
    def from_config(cls, config: dict) -> "MoeMailMailbox":
        return cls(
            api_url=config.get("moemail_api_url"),
            username=config.get("moemail_username", ""),
            password=config.get("moemail_password", ""),
            session_token=config.get("moemail_session_token", ""),
            proxy=config.get("proxy"),
        )

    def __init__(
        self,
        api_url: str = "",
        username: str = "",
        password: str = "",
        session_token: str = "",
        proxy: str = None,
    ):
        self.api = normalize_api_base_url(api_url, default="", label="MoeMail API URL")
        self.proxy = {"http": proxy, "https": proxy} if proxy else None
        self._configured_username = str(username or "").strip()
        self._configured_password = str(password or "")
        self._configured_session_token = str(session_token or "").strip()
        self._session_token = None
        self._session = None

    def _new_session(self):
        import requests

        s = requests.Session()
        s.proxies = self.proxy
        mark_session_insecure(s)
        ua = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/145.0.0.0 Safari/537.36"
        s.headers.update({"user-agent": ua, "origin": self.api, "referer": f"{self.api}/zh-CN/login"})
        return s

    def _extract_session_token(self, session) -> str:
        for cookie in session.cookies:
            if "session-token" in cookie.name:
                return cookie.value
        return ""

    def _apply_session_token(self, session, token: str) -> None:
        domain = urlparse(self.api).hostname or ""
        cookie_names = [
            "__Secure-authjs.session-token",
            "authjs.session-token",
            "__Secure-next-auth.session-token",
            "next-auth.session-token",
        ]
        for name in cookie_names:
            session.cookies.set(name, token, domain=domain, path="/")
            session.cookies.set(name, token, path="/")

    def _use_session_token(self, token: str) -> None:
        if self._session is None or token != self._session_token:
            session = self._new_session()
            self._apply_session_token(session, token)
            self._session = session
            self._session_token = token

    def _login(self, username: str, password: str, session=None) -> str:
        s = session if session is not None else self._new_session()
        with suppress_insecure_request_warning():
            csrf_r = s.get(f"{self.api}/api/auth/csrf", timeout=10)
        csrf_r.raise_for_status()
        csrf = csrf_r.json().get("csrfToken", "")
        with suppress_insecure_request_warning():
            login_resp = s.post(
                f"{self.api}/api/auth/callback/credentials",
                headers={"content-type": "application/x-www-form-urlencoded"},
                data=urlencode({
                    "username": username,
                    "password": password,
                    "csrfToken": csrf,
                    "redirect": "false",
                    "callbackUrl": self.api,
                }),
                allow_redirects=True,
                timeout=15,
            )
        login_resp.raise_for_status()
        token = self._extract_session_token(s)
        if not token:
            raise RuntimeError(f"MoeMail login failed: no session token (HTTP {login_resp.status_code})")
        self._session = s
        self._session_token = token
        return token

    def _ensure_read_session(self, account: MailboxAccount) -> None:
        auth = account.extra.get("auth", {})
        if token := auth.get("session_token"):
            self._use_session_token(token)
            return
        if auth.get("username") and auth.get("password"):
            token = self._login(auth["username"], auth["password"])
        elif self._configured_session_token:
            token = self._configured_session_token
            self._use_session_token(token)
        elif self._configured_username and self._configured_password:
            token = self._login(self._configured_username, self._configured_password)
        else:
            raise RuntimeError("MoeMail authentication requires a session token or login credentials")
        account.extra.setdefault("auth", {})["session_token"] = token

    def ensure_read_session(self, account: MailboxAccount) -> None:
        """Initialize authentication and store the token in account.extra for persistence."""
        self._ensure_read_session(account)

    def _register_and_login(self) -> dict[str, str]:
        import random, string

        s = self._new_session()
        # 注册
        username = "".join(random.choices(string.ascii_lowercase + string.digits, k=12))
        password = "Test" + "".join(random.choices(string.digits, k=8)) + "!"
        with suppress_insecure_request_warning():
            r_reg = s.post(f"{self.api}/api/auth/register",
                json={"username": username, "password": password, "turnstileToken": ""},
                timeout=15)
        print(f"[MoeMail] 注册结果: {r_reg.status_code} {r_reg.text[:80]}")
        if r_reg.status_code >= 400:
            try:
                register_error = r_reg.json().get("error") or r_reg.text
            except Exception:
                register_error = r_reg.text
            raise RuntimeError(f"MoeMail 注册失败: {str(register_error).strip() or f'HTTP {r_reg.status_code}'}")
        return {"username": username, "password": password, "session_token": self._login(username, password, s)}

    # 优先用这些域名（信誉较好，不易被 AWS/Google 等拒绝）
    _PREFERRED_DOMAINS = ("sall.cc", "cnmlgb.de", "zhooo.org", "coolkid.icu")

    def acquire_mailbox(self) -> MailboxAccount:
        account = MailboxAccount(email="")
        if self._configured_session_token or self._configured_username or self._configured_password:
            self._ensure_read_session(account)
        else:
            account.extra["auth"] = self._register_and_login()
        import random, string
        name = "".join(random.choices(string.ascii_letters + string.digits, k=8))
        # 获取可用域名列表，优先选信誉好的域名，避免被 AWS 等平台拒绝
        domain = "sall.cc"
        try:
            with suppress_insecure_request_warning():
                cfg_r = self._session.get(f"{self.api}/api/config", timeout=10)
            all_domains = [d.strip() for d in cfg_r.json().get("emailDomains", "sall.cc").split(",") if d.strip()]
            if all_domains:
                # 从可用域名中筛选优先域名，按 _PREFERRED_DOMAINS 顺序选择
                preferred = [d for d in self._PREFERRED_DOMAINS if d in all_domains]
                if preferred:
                    domain = random.choice(preferred)
                else:
                    # 无优先域名可用，从剩余中随机选
                    domain = random.choice(all_domains)
        except Exception:
            pass
        with suppress_insecure_request_warning():
            r = self._session.post(f"{self.api}/api/emails/generate",
                json={"name": name, "domain": domain, "expiryTime": 86400000},
                timeout=15)
        data = r.json()
        email = data.get("email", data.get("address", ""))
        email_id = data.get("id", "")
        print(f"[MoeMail] 生成邮箱: {email} id={email_id} domain={domain} status={r.status_code}")
        if not 200 <= r.status_code < 300 or not email_id:
            print(f"[MoeMail] 生成失败: {data}")
            generate_error = data.get("error") or data.get("message") or r.text
            raise RuntimeError(f"MoeMail 生成邮箱失败: {str(generate_error).strip() or f'HTTP {r.status_code}'}")
        if not email:
            raise RuntimeError("MoeMail 生成邮箱失败: 返回结果缺少 email")
        account.email = email
        account.external_id = str(email_id)
        return account

    def _read_mailbox(self, account: MailboxAccount) -> list[dict]:
        self._ensure_read_session(account)
        url = f"{self.api}/api/emails/{account.external_id}"
        with suppress_insecure_request_warning():
            response = self._session.get(url, timeout=10)
        if response.status_code in (401, 403):
            auth = account.extra["auth"]
            username, password = auth.get("username"), auth.get("password")
            if not (username and password):
                if username and username != self._configured_username:
                    response.raise_for_status()
                username, password = self._configured_username, self._configured_password
            if not (username and password):
                response.raise_for_status()
            auth["session_token"] = self._login(username, password)
            with suppress_insecure_request_warning():
                response = self._session.get(url, timeout=10)
        response.raise_for_status()
        if not 200 <= response.status_code < 300:
            raise RuntimeError(f"MoeMail mailbox read failed (HTTP {response.status_code})")
        messages = response.json()["messages"]
        if not isinstance(messages, list):
            raise RuntimeError("MoeMail mailbox response must contain a message list")
        return messages

    @staticmethod
    def _summary(mail: dict) -> dict:
        return {
            "id": str(mail.get("id") or ""),
            "subject": mail.get("subject") or "",
            "sender": mail.get("sender") or mail.get("from") or "",
            "received_at": mail.get("received_at") or mail.get("receivedAt") or mail.get("createdAt"),
            "preview": mail.get("preview") or "",
        }

    def list_messages(self, account: MailboxAccount, *, limit: int = 20,
                      cursor: str | None = None) -> MailboxMessagePage:
        mails = [mail for mail in self._read_mailbox(account) if mail.get("id")]
        start = int(cursor or 0)
        end = start + limit
        has_more = end < len(mails)
        return MailboxMessagePage(
            items=[MailboxMessageSummary(**self._summary(mail)) for mail in mails[start:end]],
            has_more=has_more, next_cursor=str(end) if has_more else None,
        )

    def get_message(self, account: MailboxAccount, message_id: str) -> MailboxMessageDetail:
        for mail in self._read_mailbox(account):
            if mail.get("id") and str(mail["id"]) == message_id:
                code = mail.get("verification_code")
                return MailboxMessageDetail(
                    **self._summary(mail), to=mail.get("to") or "",
                    body_text=(mail.get("body_text") or mail.get("text") or mail.get("content")
                               or mail.get("body") or ""),
                    body_html=mail.get("body_html") or mail.get("html") or "",
                    metadata={"verification_code": code} if code is not None else {},
                )
        raise MailboxMessageNotFoundError(message_id)
