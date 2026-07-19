from __future__ import annotations

from dataclasses import replace

import pytest

from platforms.grok.protocol_signup.client import GrokProtocolClient
from platforms.grok.protocol_signup.errors import GrokProtocolError
from platforms.grok.protocol_signup.models import (
    SignupMetadata,
    SignupResponse,
    SsoCredentials,
)


class FakeTransport:
    def __init__(self):
        self.closed = False

    def close(self):
        self.closed = True


class FakeMetadataCache:
    def __init__(self, metadata):
        self.metadata = metadata
        self.loads = 0
        self.invalidations = []

    def get(self, loader):
        self.loads += 1
        loaded = loader()
        self.metadata = replace(loaded, generation=self.loads)
        return self.metadata

    def invalidate(self, generation):
        self.invalidations.append(generation)
        return True


class FakeExtractor:
    def __init__(self, events, *, fail_once=False):
        self.events = events
        self.fail_once = fail_once
        self.calls = 0

    def extract(self, *, transport, signup_response):
        self.calls += 1
        self.events.append("extract_sso")
        if self.fail_once and self.calls == 1:
            raise GrokProtocolError(
                "missing", stage="extract_sso", code="sso_missing", retryable=True
            )
        return SsoCredentials("read-cookie", "write-cookie", "cookie_jar")


class RecordingClient(GrokProtocolClient):
    def __init__(self, events, **kwargs):
        self.events = events
        self.create_errors = list(kwargs.pop("create_errors", []))
        self.verify_ok = kwargs.pop("verify_ok", True)
        super().__init__(**kwargs)

    def _load_metadata(self, transport):
        self.events.append("metadata")
        return SignupMetadata(
            signup_url="https://accounts.x.ai/sign-up?redirect=grok-com",
            next_action="action",
            router_state_tree="tree",
            turnstile_sitekey="sitekey",
            fetched_at=0,
        )

    def _send_otp(self, transport, email, metadata):
        self.events.append("send_otp")

    def _verify_otp(self, transport, email, code, metadata):
        self.events.append(f"verify:{code}")
        return self.verify_ok

    def _create_account(self, transport, **kwargs):
        self.events.append("create_account")
        if self.create_errors:
            raise self.create_errors.pop(0)
        return SignupResponse(ok=True, http_status=200)

    def _password_session(self, transport, *, email, password, turnstile_token):
        self.events.append("password_session")


def make_client(events, *, extractor=None, create_errors=(), verify_ok=True):
    transport = FakeTransport()
    metadata = SignupMetadata("url", "action", "tree", "sitekey", 0)
    cache = FakeMetadataCache(metadata)
    client = RecordingClient(
        events,
        create_errors=create_errors,
        verify_ok=verify_ok,
        transport_factory=lambda: transport,
        metadata_cache=cache,
        sso_extractor=extractor or FakeExtractor(events),
        clock=lambda: 1.0,
    )
    return client, transport, cache


def test_register_solves_turnstile_before_requesting_otp():
    events = []
    client, transport, _cache = make_client(events)

    result = client.register(
        email="person@example.com",
        password="Password1!",
        receive_otp=lambda: events.append("receive_otp") or "ABC-123",
        solve_turnstile=lambda url, key: events.append("turnstile") or "captcha-token",
    )

    assert events == [
        "metadata",
        "turnstile",
        "send_otp",
        "receive_otp",
        "verify:ABC123",
        "create_account",
        "extract_sso",
    ]
    assert result.sso == "read-cookie"
    assert result.sso_rw == "write-cookie"
    assert result.metadata["registration_mode"] == "protocol"
    assert transport.closed is True


def test_register_stops_when_otp_verification_fails():
    events = []
    client, transport, _cache = make_client(events, verify_ok=False)

    with pytest.raises(GrokProtocolError) as exc_info:
        client.register(
            email="person@example.com",
            password="Password1!",
            receive_otp=lambda: "ABC123",
            solve_turnstile=lambda url, key: "captcha-token",
        )

    assert exc_info.value.code == "otp_invalid"
    assert "create_account" not in events
    assert transport.closed is True


def test_stale_action_refreshes_metadata_without_new_otp_or_turnstile():
    events = []
    error = GrokProtocolError(
        "stale", stage="create_account", code="metadata_action_not_found", retryable=True
    )
    client, _transport, cache = make_client(events, create_errors=[error])

    client.register(
        email="person@example.com",
        password="Password1!",
        receive_otp=lambda: events.append("receive_otp") or "ABC123",
        solve_turnstile=lambda url, key: events.append("turnstile") or "captcha-token",
    )

    assert events.count("turnstile") == 1
    assert events.count("receive_otp") == 1
    assert events.count("create_account") == 2
    assert cache.invalidations == [1]
    assert cache.loads == 2


def test_turnstile_rejection_performs_one_full_refresh():
    events = []
    error = GrokProtocolError(
        "rejected", stage="create_account", code="turnstile_rejected", retryable=True
    )
    client, _transport, _cache = make_client(events, create_errors=[error])

    client.register(
        email="person@example.com",
        password="Password1!",
        receive_otp=lambda: events.append("receive_otp") or "ABC123",
        solve_turnstile=lambda url, key: events.append("turnstile") or "captcha-token",
    )

    assert events.count("turnstile") == 2
    assert events.count("receive_otp") == 2
    assert events.count("create_account") == 2


def test_missing_sso_uses_password_session_with_fresh_signin_turnstile():
    events = []
    extractor = FakeExtractor(events, fail_once=True)
    client, _transport, _cache = make_client(events, extractor=extractor)

    result = client.register(
        email="person@example.com",
        password="Password1!",
        receive_otp=lambda: "ABC123",
        solve_turnstile=lambda url, key: events.append(f"turnstile:{url}") or "token",
    )

    assert "password_session" in events
    assert any("sign-in" in event for event in events if event.startswith("turnstile:"))
    assert extractor.calls == 2
    assert result.sso_rw == "write-cookie"
