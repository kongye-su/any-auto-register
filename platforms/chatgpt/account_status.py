"""ChatGPT 账号状态与 profile 查询。"""
from __future__ import annotations

from typing import Optional

from curl_cffi import requests as curl_requests


def _build_proxies(proxy: Optional[str]) -> dict | None:
    if not proxy:
        return None
    return {"http": proxy, "https": proxy}


def _parse_cookie_header(cookies: str) -> dict[str, str]:
    parsed: dict[str, str] = {}
    for part in (cookies or "").split(";"):
        part = part.strip()
        if not part or "=" not in part:
            continue
        name, value = part.split("=", 1)
        name = name.strip()
        if not name:
            continue
        parsed[name] = value.strip()
    return parsed


def extract_session_token(session_token: str = "", cookies: str = "") -> str:
    token = (session_token or "").strip()
    if token:
        return token
    return _parse_cookie_header(cookies).get("__Secure-next-auth.session-token", "")


def _fetch_profile(access_token: str, proxy: str | None = None) -> tuple[bool, dict]:
    if not access_token:
        return False, {}
    try:
        response = curl_requests.get(
            "https://chatgpt.com/backend-api/me",
            headers={
                "authorization": f"Bearer {access_token}",
                "accept": "application/json",
                "user-agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
                "(KHTML, like Gecko) Chrome/145.0.0.0 Safari/537.36",
            },
            proxies=_build_proxies(proxy),
            timeout=20,
            impersonate="chrome124",
        )
        if response.status_code == 200:
            return True, response.json()
        return False, {"status_code": response.status_code, "body": response.text[:400]}
    except Exception as exc:
        return False, {"error": str(exc)}


def fetch_chatgpt_account_state(
    *,
    access_token: str = "",
    session_token: str = "",
    cookies: str = "",
    proxy: str | None = None,
) -> dict:
    resolved_session = extract_session_token(session_token, cookies)
    state = {
        "platform": "chatgpt",
        "session_token_present": bool(resolved_session),
        "quota_note": "ChatGPT 未公开稳定的剩余额度接口，当前返回订阅状态和账号 profile 信息。",
    }

    resolved_access = access_token
    token_refresh_attempted = False

    def _refresh_access_from_session() -> bool:
        nonlocal resolved_access, token_refresh_attempted
        if not resolved_session:
            return False
        token_refresh_attempted = True
        try:
            from platforms.chatgpt.token_refresh import TokenRefreshManager

            manager = TokenRefreshManager(proxy_url=proxy)
            refresh = manager.refresh_by_session_token(resolved_session)
            if refresh.success:
                resolved_access = refresh.access_token
                state["access_token"] = refresh.access_token
                return True
            state["token_refresh_error"] = refresh.error_message
            return False
        except Exception as exc:
            state["token_refresh_error"] = str(exc)
            return False

    if not resolved_access:
        _refresh_access_from_session()

    if resolved_access:
        ok, profile = _fetch_profile(resolved_access, proxy=proxy)
        if not ok and resolved_session and not token_refresh_attempted:
            if _refresh_access_from_session():
                ok, profile = _fetch_profile(resolved_access, proxy=proxy)
        state["valid"] = ok
        if ok:
            state["profile"] = profile
            try:
                from platforms.chatgpt.payment import check_subscription_status

                class _A:
                    pass

                account = _A()
                account.access_token = resolved_access
                account.cookies = cookies
                state["subscription_status"] = check_subscription_status(account, proxy=proxy)
            except Exception as exc:
                state["subscription_error"] = str(exc)
        else:
            state["profile_error"] = profile
    else:
        state["valid"] = False
        state["profile_error"] = "缺少 access_token，且无法通过 session_token 刷新"

    return state
