from __future__ import annotations

import json
import math
from dataclasses import dataclass
from typing import Iterable

from curl_cffi import requests as cffi_requests

from platforms.grok.errors import (
    CredentialRejected,
    EgressRejected,
    ResponseParseError,
    TemporaryUpstreamError,
)

RATE_LIMITS_URL = "https://grok.com/rest/rate-limits"
DEFAULT_TIMEOUT_SECONDS = 15.0
MIN_TIMEOUT_SECONDS = 1.0
MAX_TIMEOUT_SECONDS = 30.0
MAX_RESPONSE_BYTES = 1 * 1024 * 1024

_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/131.0.0.0 Safari/537.36"
)
_MODES = ("auto", "fast")
_PLAN_BY_SIGNAL = {
    ("auto", 7): "basic",
    ("auto", 20): "basic",
    ("auto", 50): "super",
    ("auto", 150): "heavy",
    ("fast", 30): "basic",
    ("fast", 140): "super",
    ("fast", 400): "heavy",
}
_PLAN_RANK = {"basic": 0, "super": 1, "heavy": 2}


@dataclass(frozen=True, slots=True)
class ModeSignal:
    mode: str
    total: int


@dataclass(frozen=True, slots=True)
class WebCheck:
    status: str
    plan: str = "unknown"
    error_code: str = ""


def infer_web_plan(signals: Iterable[ModeSignal]) -> str:
    """Infer the lowest recognized tier, ignoring unknown positive signals."""

    recognized = [
        plan
        for signal in signals
        if (plan := _PLAN_BY_SIGNAL.get((signal.mode, signal.total))) is not None
    ]
    if not recognized:
        return "unknown"
    return min(recognized, key=_PLAN_RANK.__getitem__)


def _bounded_timeout(timeout: float) -> float:
    try:
        value = float(timeout)
    except (TypeError, ValueError):
        value = DEFAULT_TIMEOUT_SECONDS
    if not math.isfinite(value):
        value = DEFAULT_TIMEOUT_SECONDS
    return min(MAX_TIMEOUT_SECONDS, max(MIN_TIMEOUT_SECONDS, value))


def _is_cookie_octet(character: str) -> bool:
    codepoint = ord(character)
    return (
        codepoint == 0x21
        or 0x23 <= codepoint <= 0x2B
        or 0x2D <= codepoint <= 0x3A
        or 0x3C <= codepoint <= 0x5B
        or 0x5D <= codepoint <= 0x7E
    )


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
            raise ResponseParseError("response_too_large")
    return bytes(content)


class GrokWebStatusClient:
    def __init__(
        self,
        session=None,
        proxy: str | None = None,
        timeout: float = DEFAULT_TIMEOUT_SECONDS,
    ):
        self.session = session if session is not None else cffi_requests.Session(
            impersonate="chrome131"
        )
        self.timeout = _bounded_timeout(timeout)
        if proxy:
            self.session.proxies = {"http": proxy, "https": proxy}

    def check(self, sso_token: str | None) -> WebCheck:
        raw_token = "" if sso_token is None else str(sso_token)
        if any(character in raw_token for character in ("\r", "\n", "\x00")):
            return WebCheck("invalid", error_code="invalid_sso")

        token = raw_token.strip()
        if not token:
            return WebCheck("invalid", error_code="missing_sso")
        if not all(_is_cookie_octet(character) for character in token):
            return WebCheck("invalid", error_code="invalid_sso")

        signals: list[ModeSignal] = []
        errors: list[CredentialRejected | TemporaryUpstreamError] = []
        for mode in _MODES:
            try:
                signals.append(self._request_mode(mode, token))
            except (CredentialRejected, TemporaryUpstreamError) as exc:
                errors.append(exc)

        if signals:
            return WebCheck("valid", plan=infer_web_plan(signals))
        if any(isinstance(error, CredentialRejected) for error in errors):
            return WebCheck("invalid", error_code="credential_rejected")
        if any(isinstance(error, EgressRejected) for error in errors):
            return WebCheck("unknown", error_code="forbidden")
        return WebCheck("unknown", error_code=errors[0].code if errors else "network_error")

    def _request_mode(self, mode: str, token: str) -> ModeSignal:
        headers = {
            "Content-Type": "application/json",
            "Origin": "https://grok.com",
            "Referer": "https://grok.com/",
            "Accept": "*/*",
            "Accept-Language": "en-US,en;q=0.9",
            "User-Agent": _USER_AGENT,
            "Cookie": f"sso={token}",
        }
        try:
            response = self.session.post(
                RATE_LIMITS_URL,
                json={"modelName": mode},
                headers=headers,
                timeout=self.timeout,
                stream=True,
            )
        except Exception:
            raise TemporaryUpstreamError("network_error") from None

        try:
            status_code = response.status_code
            if status_code == 401:
                raise CredentialRejected("unauthorized")
            if status_code == 403:
                raise EgressRejected("forbidden")
            if not 200 <= status_code < 300:
                raise TemporaryUpstreamError(f"http_{status_code}")

            try:
                content = _read_bounded_response(response)
            except ResponseParseError:
                raise
            except Exception:
                raise TemporaryUpstreamError("network_error") from None

            try:
                payload = json.loads(content)
            except Exception:
                raise ResponseParseError("malformed_json") from None
        finally:
            close = getattr(response, "close", None)
            if callable(close):
                try:
                    close()
                except Exception:
                    pass

        if not isinstance(payload, dict):
            raise ResponseParseError("nonobject_json")
        total = payload.get("totalQueries")
        if isinstance(total, bool) or not isinstance(total, int) or total <= 0:
            raise ResponseParseError("invalid_total_queries")
        return ModeSignal(mode=mode, total=total)
