"""Grok 协议邮箱注册 worker。"""
from __future__ import annotations

from typing import Callable, Optional

from curl_cffi import requests as cffi_requests

from platforms.grok.core import GrokRegister, _rand_name, _rand_password


class GrokProtocolOauthWorker:
    REQUIRED_COOKIES = ("sso", "sso-rw")

    def __init__(
        self,
        *,
        proxy: str | None = None,
        log_fn: Callable[[str], None] = print,
    ):
        self.proxy = proxy
        self.log = log_fn

    def _new_session(self):
        session = cffi_requests.Session(impersonate="chrome131")
        if self.proxy:
            session.proxies = {"http": self.proxy, "https": self.proxy}
        session.headers.update({"user-agent": UA})
        return session

    @staticmethod
    def _cookie_names(session) -> set[str]:
        return {
            cookie.name
            for cookie in session.cookies
            if getattr(cookie, "name", "") and getattr(cookie, "value", "")
        }

    def run_with_session(self, session) -> dict:
        missing = [name for name in self.REQUIRED_COOKIES if name not in self._cookie_names(session)]
        if missing:
            raise RuntimeError(f"Grok OAuth 缺少 Cookie: {', '.join(missing)}")
        return self._authorize(session)

    def run_with_cookies(self, *, sso: str, sso_rw: str) -> dict:
        values = {"sso": str(sso or "").strip(), "sso-rw": str(sso_rw or "").strip()}
        missing = [name for name, value in values.items() if not value]
        if missing:
            raise RuntimeError(f"Grok OAuth 缺少 Cookie: {', '.join(missing)}")
        session = self._new_session()
        for name, value in values.items():
            session.cookies.set(name, value, domain=".x.ai", path="/")
        return self.run_with_session(session)

    def _authorize(self, session) -> dict:
        raise NotImplementedError


class GrokProtocolMailboxWorker:
    def __init__(
        self,
        *,
        captcha_solver=None,
        proxy: str | None = None,
        log_fn: Callable[[str], None] = print,
    ):
        self.client = GrokRegister(captcha_solver=captcha_solver, proxy=proxy, log_fn=log_fn)
        self.log = log_fn

    def run(
        self,
        *,
        email: str,
        password: str | None = None,
        otp_callback: Optional[Callable[[], str]] = None,
    ) -> dict:
        use_password = password or _rand_password()
        given_name = _rand_name()
        family_name = _rand_name()

        self.client.step1_send_otp(email)
        code = otp_callback() if otp_callback else input("验证码: ")
        if not code:
            raise RuntimeError("未获取到验证码")

        self.client.step2_verify_otp(email, code)
        signup_body = self.client.step3_signup(email, use_password, code, given_name, family_name)
        self.client.step4_set_cookies(signup_body)

        cookies = {cookie.name: cookie.value for cookie in self.client.s.cookies}
        sso = cookies.get("sso", "")
        if sso:
            self.log(f"  ✅ sso={sso[:40]}...")
        else:
            self.log("  ⚠️ 未获取到 sso cookie")

        return {
            "email": email,
            "password": use_password,
            "given_name": given_name,
            "family_name": family_name,
            "sso": sso,
            "sso_rw": cookies.get("sso-rw", ""),
        }
