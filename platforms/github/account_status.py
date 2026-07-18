"""GitHub account validity checks via session cookies."""
from __future__ import annotations

import json
import math
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlparse

from curl_cffi import requests as cffi_requests

from platforms.github.errors import TemporaryUpstreamError

SETTINGS_URL = "https://github.com/settings/profile"
DEFAULT_TIMEOUT_SECONDS = 15.0
MIN_TIMEOUT_SECONDS = 1.0
MAX_TIMEOUT_SECONDS = 30.0
MAX_RESPONSE_BYTES = 1 * 1024 * 1024
KEY_COOKIE_NAMES = ("user_session", "__Host-user_session_same_site", "_gh_sess")

_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/131.0.0.0 Safari/537.36"
)


@dataclass(frozen=True, slots=True)
class WebCheck:
    status: str
    username: str = ""
    remote_email: str = ""
    error_code: str = ""
    final_url: str = ""


def _bounded_timeout(timeout: float) -> float:
    try:
        value = float(timeout)
    except (TypeError, ValueError):
        value = DEFAULT_TIMEOUT_SECONDS
    if not math.isfinite(value):
        value = DEFAULT_TIMEOUT_SECONDS
    return min(MAX_TIMEOUT_SECONDS, max(MIN_TIMEOUT_SECONDS, value))


def _read_bounded_response(response) -> bytes:
    iter_content = getattr(response, "iter_content", None)
    chunks = iter_content() if callable(iter_content) else (response.content,)
    content = bytearray()
    for chunk in chunks:
        if not chunk:
            continue
        remaining = MAX_RESPONSE_BYTES + 1 - len(content)
        content.extend(chunk[:remaining])
        if len(content) > MAX_RESPONSE_BYTES:
            raise TemporaryUpstreamError("response_too_large")
    return bytes(content)


def _cookie_items(raw_cookies: Any) -> list[dict[str, Any]]:
    if raw_cookies is None:
        return []
    if isinstance(raw_cookies, str):
        text = raw_cookies.strip()
        if not text:
            return []
        try:
            parsed = json.loads(text)
        except Exception:
            # Support "name=value; name2=value2"
            items = []
            for part in text.split(";"):
                if "=" not in part:
                    continue
                name, value = part.split("=", 1)
                name = name.strip()
                value = value.strip()
                if name:
                    items.append({"name": name, "value": value, "domain": ".github.com", "path": "/"})
            return items
    else:
        parsed = raw_cookies

    if isinstance(parsed, dict):
        return [
            {"name": str(name), "value": str(value), "domain": ".github.com", "path": "/"}
            for name, value in parsed.items()
            if str(name or "").strip()
        ]
    if not isinstance(parsed, list):
        return []

    items: list[dict[str, Any]] = []
    for item in parsed:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or "").strip()
        value = str(item.get("value") or "")
        if not name:
            continue
        domain = str(item.get("domain") or ".github.com")
        path = str(item.get("path") or "/")
        cookie = {"name": name, "value": value, "domain": domain, "path": path}
        if "secure" in item:
            cookie["secure"] = bool(item.get("secure"))
        if "httpOnly" in item:
            cookie["httpOnly"] = bool(item.get("httpOnly"))
        items.append(cookie)
    return items


def extract_session_cookie(cookies: Any) -> str:
    items = _cookie_items(cookies)
    by_name = {str(item.get("name") or ""): str(item.get("value") or "") for item in items}
    for name in KEY_COOKIE_NAMES:
        value = by_name.get(name, "")
        if value:
            return value
    return ""


def has_key_session_cookie(cookies: Any) -> bool:
    return bool(extract_session_cookie(cookies))


def _looks_like_login_url(url: str) -> bool:
    parsed = urlparse(str(url or ""))
    path = (parsed.path or "").lower()
    return path.startswith("/login") or path.startswith("/session") or "login" == path.strip("/")


def _extract_profile_hints(html: str) -> tuple[str, str]:
    text = str(html or "")
    username = ""
    remote_email = ""
    markers = (
        ('name="login" value="', '"'),
        ('name="user[login]" value="', '"'),
        ('data-login="', '"'),
        ('"login":"', '"'),
    )
    for prefix, suffix in markers:
        start = text.find(prefix)
        if start < 0:
            continue
        start += len(prefix)
        end = text.find(suffix, start)
        if end > start:
            username = text[start:end].strip()
            if username:
                break
    email_markers = (
        ('name="user[email]" value="', '"'),
        ('type="email" value="', '"'),
    )
    for prefix, suffix in email_markers:
        start = text.find(prefix)
        if start < 0:
            continue
        start += len(prefix)
        end = text.find(suffix, start)
        if end > start:
            remote_email = text[start:end].strip()
            if remote_email:
                break
    return username, remote_email


class GithubAccountStatusClient:
    def __init__(
        self,
        session=None,
        proxy: str | None = None,
        timeout: float = DEFAULT_TIMEOUT_SECONDS,
    ):
        self.session = session if session is not None else cffi_requests.Session(impersonate="chrome131")
        self.timeout = _bounded_timeout(timeout)
        if proxy:
            self.session.proxies = {"http": proxy, "https": proxy}

    def check(self, cookies: Any) -> WebCheck:
        items = _cookie_items(cookies)
        if not items:
            return WebCheck("invalid", error_code="missing_cookies")
        if not has_key_session_cookie(items):
            return WebCheck("invalid", error_code="missing_session_cookie")

        for item in items:
            try:
                self.session.cookies.set(
                    item["name"],
                    item.get("value", ""),
                    domain=str(item.get("domain") or ".github.com"),
                    path=str(item.get("path") or "/"),
                )
            except Exception:
                # Best-effort cookie restore; continue with remaining cookies.
                continue

        headers = {
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "en-US,en;q=0.9",
            "User-Agent": _USER_AGENT,
            "Referer": "https://github.com/",
        }
        try:
            response = self.session.get(
                SETTINGS_URL,
                headers=headers,
                timeout=self.timeout,
                allow_redirects=True,
                stream=True,
            )
        except Exception:
            return WebCheck("unknown", error_code="network_error")

        try:
            status_code = int(getattr(response, "status_code", 0) or 0)
            final_url = str(getattr(response, "url", "") or "")
            if status_code in {401, 403}:
                # GitHub may 403 for egress/WAF; treat as temporary unless redirected to login.
                if _looks_like_login_url(final_url):
                    return WebCheck("invalid", error_code="credential_rejected", final_url=final_url)
                return WebCheck("unknown", error_code=f"http_{status_code}", final_url=final_url)
            if status_code >= 500:
                return WebCheck("unknown", error_code=f"http_{status_code}", final_url=final_url)
            if status_code == 429:
                return WebCheck("unknown", error_code="rate_limited", final_url=final_url)

            try:
                content = _read_bounded_response(response)
            except TemporaryUpstreamError as exc:
                return WebCheck("unknown", error_code=str(exc.code).removeprefix("github."), final_url=final_url)
            except Exception:
                return WebCheck("unknown", error_code="network_error", final_url=final_url)

            html = content.decode("utf-8", errors="ignore")
            lowered = html.lower()
            if _looks_like_login_url(final_url) or 'action="/session"' in lowered or "sign in to github" in lowered:
                return WebCheck("invalid", error_code="login_redirect", final_url=final_url)
            if status_code == 404 and "not found" in lowered:
                return WebCheck("unknown", error_code="page_not_found", final_url=final_url)
            if "settings/profile" not in final_url.lower() and "settings" not in lowered:
                # Unexpected landing page; do not mark invalid.
                return WebCheck("unknown", error_code="unexpected_page", final_url=final_url)

            username, remote_email = _extract_profile_hints(html)
            return WebCheck(
                "valid",
                username=username,
                remote_email=remote_email,
                final_url=final_url,
            )
        finally:
            close = getattr(response, "close", None)
            if callable(close):
                try:
                    close()
                except Exception:
                    pass
