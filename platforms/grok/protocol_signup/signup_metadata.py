from __future__ import annotations

import re
import threading
import time
from dataclasses import replace
from typing import Callable
from urllib.parse import quote

from .models import SignupMetadata

_RSC_PUSH_RE = re.compile(r'self\.__next_f\.push\(\[1,"((?:[^"\\]|\\.)*)"\]\)')
_CHUNK_RE = re.compile(r'src=["\'](/_next/static/chunks/[^"\']+\.js)["\']')
_ACTION_RE = re.compile(r'["\']([a-f0-9]{42})["\']', re.IGNORECASE)
_SITEKEY_PATTERNS = (
    re.compile(r'data-sitekey=["\'](0x4[0-9A-Za-z_-]{10,})["\']', re.IGNORECASE),
    re.compile(r'sitekey["\']?\s*[:=]\s*["\'](0x4[0-9A-Za-z_-]{10,})["\']', re.IGNORECASE),
    re.compile(r'(0x4AAAAA[0-9A-Za-z_-]{8,})'),
)


def _balanced_array(text: str, start: int) -> str | None:
    depth = 0
    in_string = False
    escaped = False
    for index in range(start, len(text)):
        char = text[index]
        if in_string:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                in_string = False
            continue
        if char == '"':
            in_string = True
        elif char == "[":
            depth += 1
        elif char == "]":
            depth -= 1
            if depth == 0:
                return text[start:index + 1]
    return None


def _extract_router_tree(html: str) -> str:
    direct = html.find("next-router-state-tree")
    if direct >= 0:
        start = html.find("[", direct)
        if start >= 0:
            value = _balanced_array(html, start)
            if value:
                return value

    segments = [segment.replace('\\"', '"') for segment in _RSC_PUSH_RE.findall(html)]
    joined = "\n".join(segments)
    marker = joined.find('"f":')
    if marker >= 0:
        start = joined.find("[", marker)
        outer = _balanced_array(joined, start) if start >= 0 else None
        if outer:
            inner_start = outer.find("[", 1)
            inner = _balanced_array(outer, inner_start) if inner_start >= 0 else None
            if inner:
                return inner
    raise ValueError("next-router-state-tree not found")


def _extract_sitekey(html: str) -> str:
    for pattern in _SITEKEY_PATTERNS:
        match = pattern.search(html)
        if match:
            return match.group(1)
    raise ValueError("Turnstile sitekey not found")


def _extract_action(html: str, load_chunk: Callable[[str], str]) -> str:
    paths = list(dict.fromkeys(_CHUNK_RE.findall(html)))
    if not paths:
        raise ValueError("no Next.js chunks found")
    fallback = ""
    for path in paths:
        content = str(load_chunk(path) or "")
        hashes = _ACTION_RE.findall(content)
        if not hashes:
            continue
        if "createUserAndSessionRequest" in content and "emailValidationCode" in content:
            return hashes[0]
        if not fallback:
            fallback = hashes[0]
    if fallback:
        return fallback
    raise ValueError("signup server action not found")


def parse_signup_metadata(
    html: str,
    *,
    signup_url: str,
    load_chunk: Callable[[str], str],
    fetched_at: float | None = None,
) -> SignupMetadata:
    router_tree = _extract_router_tree(str(html or ""))
    return SignupMetadata(
        signup_url=str(signup_url),
        next_action=_extract_action(str(html or ""), load_chunk),
        router_state_tree=quote(router_tree, safe=""),
        turnstile_sitekey=_extract_sitekey(str(html or "")),
        fetched_at=float(time.time() if fetched_at is None else fetched_at),
    )


class SignupMetadataCache:
    def __init__(self, *, ttl_sec: float = 300.0, clock: Callable[[], float] = time.time) -> None:
        self.ttl_sec = max(1.0, float(ttl_sec))
        self.clock = clock
        self._condition = threading.Condition()
        self._value: SignupMetadata | None = None
        self._refreshing = False
        self._generation = 0

    def _fresh(self, value: SignupMetadata | None) -> bool:
        return bool(value and self.clock() - value.fetched_at < self.ttl_sec)

    def get(self, loader: Callable[[], SignupMetadata]) -> SignupMetadata:
        with self._condition:
            if self._fresh(self._value):
                return self._value  # type: ignore[return-value]
            while self._refreshing:
                self._condition.wait()
                if self._fresh(self._value):
                    return self._value  # type: ignore[return-value]
            self._refreshing = True

        try:
            loaded = loader()
        except Exception:
            with self._condition:
                self._refreshing = False
                self._condition.notify_all()
            raise

        with self._condition:
            self._generation += 1
            self._value = replace(loaded, generation=self._generation)
            self._refreshing = False
            self._condition.notify_all()
            return self._value

    def invalidate(self, generation: int) -> bool:
        with self._condition:
            if self._value is None or self._value.generation != int(generation):
                return False
            self._value = None
            return True
