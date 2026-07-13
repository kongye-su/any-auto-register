from __future__ import annotations

import sys
import types

import pytest


class _SessionPlaceholder:
    def __init__(self, *args, **kwargs):
        raise AssertionError("production curl session must not be created in this test")


if "curl_cffi" not in sys.modules:
    curl_cffi = types.ModuleType("curl_cffi")
    curl_cffi.requests = types.SimpleNamespace(Session=_SessionPlaceholder)
    sys.modules["curl_cffi"] = curl_cffi

from platforms.grok.protocol_mailbox import GrokProtocolOauthWorker


class FakeCookie:
    def __init__(self, name: str, value: str):
        self.name = name
        self.value = value


class FakeCookies:
    def __init__(self, values=()):
        self.values = [FakeCookie(name, value) for name, value in values]

    def __iter__(self):
        return iter(self.values)

    def set(self, name, value, **kwargs):
        self.values = [cookie for cookie in self.values if cookie.name != name]
        self.values.append(FakeCookie(name, value))


class FakeSession:
    def __init__(self, cookies=()):
        self.cookies = FakeCookies(cookies)
        self.proxies = {}
        self.headers = {}
        self.calls = []


def test_run_with_session_requires_both_sso_cookies():
    worker = GrokProtocolOauthWorker(log_fn=lambda message: None)
    session = FakeSession((("sso", "read-token"),))

    with pytest.raises(RuntimeError, match="sso-rw"):
        worker.run_with_session(session)

    assert session.calls == []


def test_run_with_cookies_injects_both_cookies(monkeypatch):
    worker = GrokProtocolOauthWorker(log_fn=lambda message: None)
    session = FakeSession()
    monkeypatch.setattr(worker, "_new_session", lambda: session)
    monkeypatch.setattr(worker, "_authorize", lambda current: {"session": current})

    result = worker.run_with_cookies(sso="read-token", sso_rw="write-token")

    assert result == {"session": session}
    assert {cookie.name: cookie.value for cookie in session.cookies} == {
        "sso": "read-token",
        "sso-rw": "write-token",
    }
