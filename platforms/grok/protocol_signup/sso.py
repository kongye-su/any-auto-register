from __future__ import annotations

import base64
import json
import re
import time
from collections.abc import Callable, Iterable
from typing import Any
from urllib.parse import unquote

from .errors import GrokProtocolError
from .models import SignupResponse, SsoCredentials

_COOKIE_URL_RE = re.compile(r'https://[^"\s\\]+/set-cookie[^"\s\\]*', re.IGNORECASE)


def _normalize_text(value: str) -> str:
    text = str(value or "")
    for _ in range(3):
        updated = (
            text.replace("\\u0026", "&")
            .replace("\\u003d", "=")
            .replace("\\u003f", "?")
            .replace("\\u002F", "/")
            .replace("\\u002f", "/")
            .replace("\\/", "/")
            .replace("&amp;", "&")
        )
        if updated == text:
            break
        text = updated
    return text


def parse_cookie_header(value: str) -> tuple[str, str] | None:
    head = str(value or "").split(";", 1)[0].strip()
    if "=" not in head:
        return None
    name, cookie_value = head.split("=", 1)
    name = name.strip()
    if not name:
        return None
    return name, cookie_value.strip()


def parse_set_cookie_urls(rsc_body: str) -> list[str]:
    text = _normalize_text(rsc_body)
    return list(dict.fromkeys(unquote(match) for match in _COOKIE_URL_RE.findall(text)))


def _decode_jwt_payload(token: str) -> dict[str, Any] | None:
    parts = str(token or "").split(".")
    if len(parts) != 3:
        return None
    try:
        raw = parts[1] + "=" * (-len(parts[1]) % 4)
        payload = json.loads(base64.urlsafe_b64decode(raw.encode()))
    except Exception:
        return None
    return payload if isinstance(payload, dict) else None


def _validate_cookie(name: str, value: str, *, now: float) -> str:
    token = str(value or "").strip()
    if not token or token.lower() in {"null", "undefined", "none"}:
        raise GrokProtocolError(
            f"missing {name} cookie",
            stage="extract_sso",
            code="sso_missing" if name == "sso" else "sso_rw_missing",
        )
    if len(token) < 8:
        raise GrokProtocolError(
            f"invalid {name} cookie",
            stage="extract_sso",
            code="sso_invalid" if name == "sso" else "sso_rw_invalid",
        )
    payload = _decode_jwt_payload(token)
    if token.startswith("eyJ") and payload is None:
        raise GrokProtocolError(
            f"invalid {name} JWT",
            stage="extract_sso",
            code="sso_invalid" if name == "sso" else "sso_rw_invalid",
        )
    if payload is not None and payload.get("exp") is not None:
        try:
            expired = float(payload["exp"]) <= now
        except (TypeError, ValueError):
            expired = True
        if expired:
            raise GrokProtocolError(
                f"expired {name} cookie",
                stage="extract_sso",
                code="sso_expired" if name == "sso" else "sso_rw_expired",
            )
    return token


class SsoExtractor:
    def __init__(
        self,
        *,
        log_fn: Callable[[str], None] = lambda _message: None,
        landing_urls: Iterable[str] = (
            "https://accounts.x.ai/",
            "https://accounts.x.ai/sign-in?redirect=grok-com",
            "https://grok.com/",
        ),
        clock: Callable[[], float] = time.time,
    ) -> None:
        self.log = log_fn
        self.landing_urls = tuple(landing_urls)
        self.clock = clock

    def _credentials(self, values: dict[str, str], source: str) -> SsoCredentials | None:
        if not values.get("sso") or not values.get("sso-rw"):
            return None
        credentials = SsoCredentials(
            sso=_validate_cookie("sso", values["sso"], now=self.clock()),
            sso_rw=_validate_cookie("sso-rw", values["sso-rw"], now=self.clock()),
            source=source,
        )
        self.log(f"SSO recovered source={source}")
        return credentials

    @staticmethod
    def _transport_values(transport: Any) -> dict[str, str]:
        return dict(transport.cookies(("sso", "sso-rw")) or {})

    def extract(self, *, transport: Any, signup_response: SignupResponse) -> SsoCredentials:
        values = self._transport_values(transport)
        if credentials := self._credentials(values, "cookie_jar"):
            return credentials

        set_cookie_values: dict[str, str] = {}
        for header in signup_response.set_cookies:
            parsed = parse_cookie_header(header)
            if not parsed:
                continue
            name, value = parsed
            if name in {"sso", "sso-rw"}:
                set_cookie_values[name] = value
                try:
                    transport.set_cookie(name, value, domain=".x.ai")
                except Exception:
                    pass
        if credentials := self._credentials(set_cookie_values, "create_set_cookie"):
            return credentials

        for url in parse_set_cookie_urls(signup_response.rsc_body):
            transport.request(
                "GET",
                url,
                headers=transport.browser_headers(),
                allow_redirects=True,
            )
            if credentials := self._credentials(
                self._transport_values(transport), "rsc_cookie_chain"
            ):
                return credentials

        for url in self.landing_urls:
            transport.request(
                "GET",
                url,
                headers=transport.browser_headers(),
                allow_redirects=True,
            )
            if credentials := self._credentials(
                self._transport_values(transport), "landing_page"
            ):
                return credentials

        final_values = self._transport_values(transport)
        if final_values.get("sso"):
            raise GrokProtocolError(
                "sso-rw cookie was not received",
                stage="extract_sso",
                code="sso_rw_missing",
                retryable=True,
            )
        raise GrokProtocolError(
            "sso cookie was not received",
            stage="extract_sso",
            code="sso_missing",
            retryable=True,
        )
