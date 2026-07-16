"""Grok 协议邮箱注册 worker。"""
from __future__ import annotations

import base64
import hashlib
import json
import re
import secrets
import threading
from datetime import datetime, timedelta, timezone
from typing import Callable, Optional

from curl_cffi import requests as cffi_requests

from core.config_store import config_store
from platforms.grok.core import GrokRegister, _rand_name, _rand_password
from platforms.grok.errors import CredentialRejected, TemporaryUpstreamError


GROK_OAUTH_CLIENT_ID = "b1a00492-073a-47ea-816f-4c329264a828"
GROK_OAUTH_ISSUER = "https://auth.x.ai"
GROK_OAUTH_BASE_URL = "https://cli-chat-proxy.grok.com/v1"
GROK_OAUTH_AUTHORIZE_URL = f"{GROK_OAUTH_ISSUER}/oauth2/authorize"
GROK_OAUTH_TOKEN_URL = f"{GROK_OAUTH_ISSUER}/oauth2/token"
GROK_OAUTH_REDIRECT_URI = "http://127.0.0.1:56121/callback"
GROK_OAUTH_SCOPE = (
    "openid profile email offline_access grok-cli:access "
    "api:access conversations:read conversations:write"
)
GROK_OAUTH_REFERRER = "grok-build"
GROK_OAUTH_VERSION = "0.2.93"
# consent 端点是 Next.js Server Action，靠 Next-Action 头路由到具体 action。
# 该 ID 是构建期哈希，x.ai 每次重新部署都会变化，写死会导致 404
# "Server action not found."。下面的值仅作缓存缺失时的初始种子，实际使用
# 的值会在运行时从 consent 页引用的 JS chunk 中动态解析并缓存。
GROK_OAUTH_NEXT_ACTION = "4005315a1d7e426de592990bb54bb37471f39dd6d2"
# consent 提交对应的 server action 函数名，用于在 JS chunk 中定位当前 action ID。
GROK_CONSENT_ACTION_NAME = "submitOAuth2Consent"
# 动态解析出的 action ID 缓存 key（存 config_store，不进配置白名单）。
GROK_CONSENT_ACTION_CACHE_KEY = "_grok_consent_next_action"
GROK_BROWSER_UA = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/133.0.0.0 Safari/537.36"
)
GROK_TOKEN_UA = f"grok-pager/{GROK_OAUTH_VERSION} grok-shell/{GROK_OAUTH_VERSION} (linux; x86_64)"


def _base64url(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).rstrip(b"=").decode("ascii")


def _new_auth_code_flow() -> dict[str, str]:
    code_verifier = _base64url(secrets.token_bytes(32))
    return {
        "state": _base64url(secrets.token_bytes(16)),
        "nonce": _base64url(secrets.token_bytes(16)),
        "code_verifier": code_verifier,
        "code_challenge": _base64url(hashlib.sha256(code_verifier.encode("ascii")).digest()),
    }


def _browser_headers() -> dict[str, str]:
    return {
        "User-Agent": GROK_BROWSER_UA,
        "Sec-CH-UA": '"Not(A:Brand";v="99", "Google Chrome";v="133", "Chromium";v="133"',
        "Sec-CH-UA-Mobile": "?0",
        "Sec-CH-UA-Platform": '"Linux"',
        "Accept-Language": "en-US,en;q=0.9",
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,application/json;q=0.8,*/*;q=0.7",
        "Upgrade-Insecure-Requests": "1",
        "Sec-Fetch-Site": "none",
        "Sec-Fetch-Mode": "navigate",
        "Sec-Fetch-Dest": "document",
    }


def _consent_headers(consent_url: str, next_action: str) -> dict[str, str]:
    return {
        "User-Agent": GROK_BROWSER_UA,
        "Sec-CH-UA": '"Not(A:Brand";v="99", "Google Chrome";v="133", "Chromium";v="133"',
        "Sec-CH-UA-Mobile": "?0",
        "Sec-CH-UA-Platform": '"Linux"',
        "Accept-Language": "en-US,en;q=0.9",
        "Accept": "text/x-component",
        "Content-Type": "text/plain;charset=UTF-8",
        "Origin": "https://accounts.x.ai",
        "Referer": consent_url,
        "Sec-Fetch-Site": "same-origin",
        "Sec-Fetch-Mode": "cors",
        "Sec-Fetch-Dest": "empty",
        "Next-Action": next_action,
    }


def _token_headers() -> dict[str, str]:
    return {
        "User-Agent": GROK_TOKEN_UA,
        "Accept": "*/*",
        "X-Grok-Client-Version": GROK_OAUTH_VERSION,
        "Content-Type": "application/x-www-form-urlencoded",
    }


def _consent_payload(flow: dict[str, str]) -> dict[str, str]:
    return {
        "action": "allow",
        "clientId": GROK_OAUTH_CLIENT_ID,
        "redirectUri": GROK_OAUTH_REDIRECT_URI,
        "scope": GROK_OAUTH_SCOPE,
        "state": flow["state"],
        "codeChallenge": flow["code_challenge"],
        "codeChallengeMethod": "S256",
        "nonce": flow["nonce"],
        "principalType": "User",
        "principalId": "",
        "referrer": GROK_OAUTH_REFERRER,
    }


def _require_success(response, stage: str) -> None:
    status_code = int(response.status_code)
    if not 200 <= status_code < 300:
        raise RuntimeError(f"Grok OAuth {stage} HTTP {status_code}")


def _parse_consent_code(body: str) -> str:
    for line in str(body or "").splitlines():
        json_start = line.find("{")
        if json_start < 0:
            continue
        try:
            payload = json.loads(line[json_start:])
        except (TypeError, ValueError):
            continue
        if not isinstance(payload, dict):
            continue
        if payload.get("success") is False:
            detail = str(payload.get("error") or payload.get("action") or "unknown error")
            raise RuntimeError(f"Grok OAuth consent 失败: {detail}")
        code = str(payload.get("code") or "").strip()
        if code:
            return code
    raise RuntimeError("Grok OAuth consent 响应缺少 code")


# createServerReference("<id>", callServer, void 0, findSourceMapURL, "<actionName>")
# id 为 40~64 位 hex（consent 实测 42 位）。actionName 位于其后同一调用内。
_SERVER_REF_RE = re.compile(
    r'createServerReference\)?\(\s*["\']([0-9a-f]{40,64})["\']'
    r'(?:[^)]*?["\']([A-Za-z0-9_$]+)["\'])?'
)
_CHUNK_RE = re.compile(r'/_next/static/[^\s"\'<>]+\.js')


def _consent_action_not_found(response) -> bool:
    """判断 consent 响应是否为 Next-Action 失效（构建哈希过期）。

    Next.js 找不到对应 server action 时返回 404 且正文为
    "Server action not found."。据此触发重新解析。
    """
    try:
        status_code = int(response.status_code)
    except (TypeError, ValueError):
        return False
    if status_code != 404:
        return False
    return "server action not found" in str(response.text or "").lower()


def _resolve_consent_action_id(session, consent_html: str) -> str | None:
    """从 consent 页引用的 JS chunk 中解析 submitOAuth2Consent 的 action ID。

    逐个下载页面引用的 chunk，扫描createServerReference 注册点，命中目标函数名即返回。
    """
    chunks = list(dict.fromkeys(_CHUNK_RE.findall(consent_html or "")))
    for path in chunks:
        try:
            resp = session.get(
                "https://accounts.x.ai" + path,
                headers={"User-Agent": GROK_BROWSER_UA},
                timeout=15,
            )
        except Exception:  # noqa: BLE001 - 单个 chunk 拉取失败不应中断解析
            continue
        if int(resp.status_code) != 200:
            continue
        for action_id, name in _SERVER_REF_RE.findall(resp.text or ""):
            if name == GROK_CONSENT_ACTION_NAME:
                return action_id
    return None


def _cached_consent_action_id() -> str:
    cached = str(config_store.get(GROK_CONSENT_ACTION_CACHE_KEY) or "").strip()
    return cached or GROK_OAUTH_NEXT_ACTION


def _store_consent_action_id(action_id: str) -> None:
    action_id = str(action_id or "").strip()
    if action_id:
        config_store.set(GROK_CONSENT_ACTION_CACHE_KEY, action_id)


# action ID 失效时全局串行刷新：一个线程解析，其他等锁；
# 若解析失败，锁释放后由下一个等待线程接棒。
_consent_action_refresh_lock = threading.Lock()


def _refresh_consent_action_id(
    session,
    consent_html: str,
    stale_action_id: str,
) -> str:
    """失效时 single-flight 解析并缓存新的 Next-Action。"""
    stale_action_id = str(stale_action_id or "").strip()
    with _consent_action_refresh_lock:
        cached = _cached_consent_action_id()
        if cached and cached != stale_action_id:
            return cached
        resolved = str(_resolve_consent_action_id(session, consent_html) or "").strip()
        if not resolved:
            raise RuntimeError("Grok OAuth 无法解析 consent action ID")
        if resolved != stale_action_id:
            try:
                _store_consent_action_id(resolved)
            except Exception:
                # 缓存写失败不阻断本次授权
                pass
        return resolved


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _format_utc(value: datetime) -> str:
    return value.astimezone(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _jwt_exp(access_token: str) -> datetime | None:
    parts = str(access_token or "").split(".")
    if len(parts) < 2:
        return None
    try:
        payload_part = parts[1] + "=" * (-len(parts[1]) % 4)
        payload = json.loads(base64.urlsafe_b64decode(payload_part).decode("utf-8"))
        exp = float(payload.get("exp") or 0)
        if exp <= 0:
            return None
        return datetime.fromtimestamp(exp, tz=timezone.utc)
    except (TypeError, ValueError, UnicodeDecodeError, json.JSONDecodeError):
        return None


def _normalize_expires_in(value) -> int:
    try:
        expires_in = int(value)
    except (TypeError, ValueError):
        expires_in = 0
    return expires_in if expires_in > 0 else 21600


def _token_metadata(payload: dict, *, require_refresh_token: bool = True) -> dict:
    if not isinstance(payload, dict):
        raise RuntimeError("Grok OAuth token 响应不是 JSON 对象")
    access_token = str(payload.get("access_token") or "").strip()
    refresh_token = str(payload.get("refresh_token") or "").strip()
    if not access_token:
        raise RuntimeError("Grok OAuth token 响应缺少 access_token")
    if require_refresh_token and not refresh_token:
        raise RuntimeError("Grok OAuth token 响应缺少 refresh_token")

    now = _utc_now()
    expires_in = _normalize_expires_in(payload.get("expires_in"))
    expired = _jwt_exp(access_token) or (now + timedelta(seconds=expires_in))
    return {
        "auth_kind": "oauth",
        "access_token": access_token,
        "refresh_token": refresh_token,
        "id_token": str(payload.get("id_token") or "").strip(),
        "token_type": str(payload.get("token_type") or "Bearer").strip() or "Bearer",
        "expires_in": expires_in,
        "expired": _format_utc(expired),
        "last_refresh": _format_utc(now),
    }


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
        session.headers.update({"user-agent": GROK_BROWSER_UA})
        return session

    @staticmethod
    def _cookie_names(session) -> set[str]:
        return {
            key
            for key in session.cookies.keys()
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

    def refresh_with_token(self, refresh_token: str) -> dict:
        refresh_token = str(refresh_token or "").strip()
        if not refresh_token:
            raise RuntimeError("Grok OAuth 缺少 refresh_token")

        self.log("Grok OAuth: 刷新 Token")
        session = self._new_session()
        try:
            response = session.post(
                GROK_OAUTH_TOKEN_URL,
                data={
                    "grant_type": "refresh_token",
                    "refresh_token": refresh_token,
                    "client_id": GROK_OAUTH_CLIENT_ID,
                },
                headers=_token_headers(),
                timeout=15,
            )
        except Exception:
            raise TemporaryUpstreamError("refresh_network_error") from None

        try:
            status_code = int(response.status_code)
        except (TypeError, ValueError):
            raise TemporaryUpstreamError("refresh_invalid_response") from None
        if status_code in {400, 401}:
            raise CredentialRejected(f"refresh_http_{status_code}")
        if not 200 <= status_code < 300:
            raise TemporaryUpstreamError(f"refresh_http_{status_code}")

        try:
            payload = response.json()
        except Exception:
            raise TemporaryUpstreamError("refresh_invalid_response") from None
        if not isinstance(payload, dict):
            raise TemporaryUpstreamError("refresh_invalid_response")
        if not str(payload.get("access_token") or "").strip():
            raise CredentialRejected("refresh_missing_access_token")
        result = _token_metadata(payload, require_refresh_token=False)
        self.log(f"Grok OAuth: 刷新完成，有效期 {result['expired']}")
        return result

    def _post_consent(self, session, consent_url: str, flow: dict, action_id: str):
        return session.post(
            consent_url,
            data=json.dumps([_consent_payload(flow)], separators=(",", ":")),
            headers=_consent_headers(consent_url, action_id),
            timeout=15,
        )

    def _submit_consent(self, session, consent_url: str, consent_html: str, flow: dict) -> str:
        """提交 consent 并返回授权 code。

        优先用缓存的 Next-Action ID。若命中失效（404 "Server action not
        found."，即 x.ai 重新部署导致构建哈希变化），则从 consent 页引用的
        JS chunk 中重新解析当前 action ID，更新缓存后重试一次。
        """
        action_id = _cached_consent_action_id()
        self.log("Grok OAuth: 确认授权")
        consent_response = self._post_consent(session, consent_url, flow, action_id)

        if _consent_action_not_found(consent_response):
            self.log("Grok OAuth: Next-Action 已失效，重新解析")
            resolved = _refresh_consent_action_id(session, consent_html, action_id)
            if resolved != action_id:
                self.log(f"Grok OAuth: 已更新 Next-Action = {resolved}")
            consent_response = self._post_consent(session, consent_url, flow, resolved)

        _require_success(consent_response, "consent")
        return _parse_consent_code(consent_response.text)

    def _authorize(self, session) -> dict:
        flow = _new_auth_code_flow()
        self.log("Grok OAuth: 发起授权")
        authorize_response = session.get(
            GROK_OAUTH_AUTHORIZE_URL,
            params={
                "response_type": "code",
                "client_id": GROK_OAUTH_CLIENT_ID,
                "redirect_uri": GROK_OAUTH_REDIRECT_URI,
                "scope": GROK_OAUTH_SCOPE,
                "code_challenge": flow["code_challenge"],
                "code_challenge_method": "S256",
                "state": flow["state"],
                "nonce": flow["nonce"],
                "referrer": GROK_OAUTH_REFERRER,
            },
            headers=_browser_headers(),
            allow_redirects=True,
            timeout=15,
        )
        _require_success(authorize_response, "authorize")
        consent_url = str(authorize_response.url or "")
        if "sign-in" in consent_url or "sign-up" in consent_url:
            raise RuntimeError("Grok OAuth SSO Cookie 无效")
        if "/oauth2/consent" not in consent_url:
            raise RuntimeError(f"Grok OAuth 未进入 consent 页面: {consent_url}")

        consent_html = str(authorize_response.text or "")
        code = self._submit_consent(session, consent_url, consent_html, flow)

        self.log("Grok OAuth: 交换 Token")
        token_response = session.post(
            GROK_OAUTH_TOKEN_URL,
            data={
                "grant_type": "authorization_code",
                "code": code,
                "redirect_uri": GROK_OAUTH_REDIRECT_URI,
                "client_id": GROK_OAUTH_CLIENT_ID,
                "code_verifier": flow["code_verifier"],
            },
            headers=_token_headers(),
            timeout=15,
        )
        _require_success(token_response, "token")
        try:
            token_payload = token_response.json()
        except (TypeError, ValueError) as exc:
            raise RuntimeError("Grok OAuth token 响应不是有效 JSON") from exc
        result = _token_metadata(token_payload)
        self.log(f"Grok OAuth: 授权完成，有效期 {result['expired']}")
        return result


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
            self.log("  ✅ 已获取 sso cookie")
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
