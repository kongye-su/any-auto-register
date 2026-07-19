from __future__ import annotations

import re
from collections.abc import Iterable
from typing import Any

from .models import TransportResponse

DEFAULT_IMPERSONATE = "chrome145"
DEFAULT_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/145.0.0.0 Safari/537.36"
)
DEFAULT_SEC_CH_UA = '"Chromium";v="145", "Google Chrome";v="145", "Not/A)Brand";v="99"'

_COOKIE_BOUNDARY = re.compile(r",(?=\s*[!#$%&'*+.^_`|~0-9A-Za-z-]+=)")


def split_set_cookie_header(value: str) -> list[str]:
    raw = str(value or "").strip()
    if not raw:
        return []
    return [part.strip() for part in _COOKIE_BOUNDARY.split(raw) if part.strip()]


def cookie_values(cookie_store: Any, names: Iterable[str]) -> dict[str, str]:
    requested = {str(name) for name in names if str(name)}
    values: dict[str, str] = {}

    try:
        jar = getattr(cookie_store, "jar", None)
        if jar is not None:
            for cookie in jar:
                name = str(getattr(cookie, "name", "") or "")
                value = getattr(cookie, "value", None)
                if name in requested and value is not None:
                    values[name] = str(value)
    except Exception:
        pass

    try:
        get_dict = getattr(cookie_store, "get_dict", None)
        if callable(get_dict):
            for name, value in dict(get_dict()).items():
                name = str(name)
                if name in requested and value is not None:
                    values.setdefault(name, str(value))
    except Exception:
        pass

    try:
        items = getattr(cookie_store, "items", None)
        if callable(items):
            for name, value in items():
                name = str(name)
                if name in requested and value is not None:
                    values.setdefault(name, str(value))
    except Exception:
        pass

    return values


class GrokProtocolTransport:
    def __init__(
        self,
        *,
        proxy: str | None = None,
        timeout: float = 30.0,
        impersonate: str = DEFAULT_IMPERSONATE,
        session: Any | None = None,
    ) -> None:
        self.proxy = str(proxy or "").strip()
        self.timeout = float(timeout)
        self.impersonate = str(impersonate or DEFAULT_IMPERSONATE)
        if session is None:
            from curl_cffi import requests as cffi_requests

            session = cffi_requests.Session(impersonate=self.impersonate)
        self.session = session

    @staticmethod
    def browser_headers() -> dict[str, str]:
        return {
            "user-agent": DEFAULT_USER_AGENT,
            "accept-language": "zh-CN,zh;q=0.9",
            "sec-ch-ua": DEFAULT_SEC_CH_UA,
            "sec-ch-ua-mobile": "?0",
            "sec-ch-ua-platform": '"Windows"',
        }

    def request(
        self,
        method: str,
        url: str,
        *,
        headers: dict[str, str] | None = None,
        body: bytes | str | None = None,
        allow_redirects: bool = False,
    ) -> TransportResponse:
        kwargs: dict[str, Any] = {
            "method": str(method).upper(),
            "url": str(url),
            "headers": dict(headers or {}),
            "data": body,
            "timeout": self.timeout,
            "allow_redirects": bool(allow_redirects),
        }
        if self.proxy:
            kwargs["proxies"] = {"http": self.proxy, "https": self.proxy}
        response = self.session.request(**kwargs)
        raw_set_cookie = str(
            response.headers.get("set-cookie")
            or response.headers.get("Set-Cookie")
            or ""
        )
        return TransportResponse(
            status_code=int(response.status_code),
            headers={str(key).lower(): str(value) for key, value in response.headers.items()},
            set_cookies=split_set_cookie_header(raw_set_cookie),
            body=bytes(response.content or b""),
            url=str(getattr(response, "url", url) or url),
        )

    def cookies(self, names: Iterable[str]) -> dict[str, str]:
        return cookie_values(self.session.cookies, names)

    def set_cookie(self, name: str, value: str, *, domain: str) -> None:
        self.session.cookies.set(name, value, domain=domain)

    def close(self) -> None:
        self.session.close()

    def __enter__(self) -> "GrokProtocolTransport":
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()
