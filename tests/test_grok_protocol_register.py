from __future__ import annotations

from contextlib import nullcontext
from types import SimpleNamespace

from core.base_platform import RegisterConfig
from platforms.grok.plugin import GrokPlatform
from platforms.grok.protocol_register import GrokProtocolMailboxWorker
from platforms.grok.protocol_signup.models import ProtocolRegistrationResult


class FakeSolver:
    def __init__(self):
        self.calls = []

    def solve_turnstile(self, page_url, site_key):
        self.calls.append((page_url, site_key))
        return "captcha-token"


class FakeClient:
    def __init__(self):
        self.calls = []

    def register(self, **kwargs):
        self.calls.append(kwargs)
        assert kwargs["receive_otp"]() == "ABC-123"
        assert kwargs["solve_turnstile"]("signup-url", "site-key") == "captcha-token"
        return ProtocolRegistrationResult(
            email=kwargs["email"],
            password=kwargs["password"],
            given_name="Given",
            family_name="Family",
            sso="read-cookie",
            sso_rw="write-cookie",
            metadata={
                "registration_mode": "protocol",
                "protocol_engine": "xconsole",
                "protocol_version": "1",
                "sso_source": "cookie_jar",
                "stage_timings_ms": {"total": 10},
            },
        )


class PassthroughCaptchaController:
    def solve(self, solver, page_url, site_key):
        return solver.solve_turnstile(page_url, site_key)


def test_worker_adapts_current_otp_captcha_proxy_and_result_shape():
    solver = FakeSolver()
    client = FakeClient()
    logs = []
    worker = GrokProtocolMailboxWorker(
        captcha_solver=solver,
        proxy="http://127.0.0.1:7890",
        log_fn=logs.append,
        client=client,
        admission_controller=SimpleNamespace(slot=nullcontext),
        captcha_controller=PassthroughCaptchaController(),
    )

    result = worker.run(
        email="person@example.com",
        password="Password1!",
        otp_callback=lambda: "ABC-123",
    )

    assert solver.calls == [("signup-url", "site-key")]
    assert result == {
        "email": "person@example.com",
        "password": "Password1!",
        "given_name": "Given",
        "family_name": "Family",
        "sso": "read-cookie",
        "sso_rw": "write-cookie",
        "registration_mode": "protocol",
        "protocol_engine": "xconsole",
        "protocol_version": "1",
        "sso_source": "cookie_jar",
        "stage_timings_ms": {"total": 10},
    }


def test_protocol_mailbox_public_import_uses_new_worker_without_moving_oauth():
    from platforms.grok.protocol_mailbox import (
        GrokProtocolMailboxWorker as PublicWorker,
        GrokProtocolOauthWorker,
    )

    assert PublicWorker is GrokProtocolMailboxWorker
    assert GrokProtocolOauthWorker.__module__ == "platforms.grok.protocol_mailbox"


def test_platform_protocol_adapter_builds_new_worker():
    platform = GrokPlatform(config=RegisterConfig(executor_type="protocol"))
    adapter = platform.build_protocol_mailbox_adapter()
    solver = FakeSolver()
    ctx = SimpleNamespace(proxy=None, log=lambda _message: None)
    artifacts = SimpleNamespace(captcha_solver=solver)

    worker = adapter.worker_builder(ctx, artifacts)

    assert isinstance(worker, GrokProtocolMailboxWorker)


def test_platform_result_mapper_preserves_protocol_metadata():
    platform = GrokPlatform(config=RegisterConfig(executor_type="protocol"))

    result = platform._map_grok_result(
        {
            "email": "person@example.com",
            "password": "Password1!",
            "sso": "read-cookie",
            "sso_rw": "write-cookie",
            "registration_mode": "protocol",
            "protocol_engine": "xconsole",
            "protocol_version": "1",
            "sso_source": "cookie_jar",
            "stage_timings_ms": {"total": 10},
        }
    )

    assert result.extra["registration_mode"] == "protocol"
    assert result.extra["protocol_engine"] == "xconsole"
    assert result.extra["stage_timings_ms"] == {"total": 10}
