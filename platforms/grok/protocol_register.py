from __future__ import annotations

from typing import Callable, Optional

from platforms.grok.protocol_signup.client import GrokProtocolClient
from platforms.grok.protocol_signup.concurrency import (
    CaptchaCapacityController,
    ProtocolAdmissionController,
)
from platforms.grok.protocol_signup.models import ProtocolEvent
from platforms.grok.protocol_signup.signup_metadata import SignupMetadataCache
from platforms.grok.protocol_signup.sso import SsoExtractor
from platforms.grok.protocol_signup.transport import GrokProtocolTransport

_METADATA_CACHE = SignupMetadataCache(ttl_sec=300)
_PROTOCOL_ADMISSION = ProtocolAdmissionController(limit=3)
_CAPTCHA_CAPACITY = CaptchaCapacityController(local_limit=1, remote_limit=3)


class GrokProtocolMailboxWorker:
    def __init__(
        self,
        *,
        captcha_solver=None,
        proxy: str | None = None,
        log_fn: Callable[[str], None] = print,
        client: GrokProtocolClient | None = None,
        admission_controller: ProtocolAdmissionController | None = None,
        captcha_controller: CaptchaCapacityController | None = None,
    ) -> None:
        self.captcha_solver = captcha_solver
        self.proxy = str(proxy or "").strip()
        self.log = log_fn
        self.admission_controller = admission_controller or _PROTOCOL_ADMISSION
        self.captcha_controller = captcha_controller or _CAPTCHA_CAPACITY
        self.client = client or GrokProtocolClient(
            transport_factory=lambda: GrokProtocolTransport(proxy=self.proxy),
            metadata_cache=_METADATA_CACHE,
            sso_extractor=SsoExtractor(log_fn=self._log_sso_stage),
        )

    def _log_sso_stage(self, message: str) -> None:
        self.log(f"[Grok Protocol] {message}")

    def _progress(self, event: ProtocolEvent) -> None:
        self.log(f"[Grok Protocol] {event.message}")

    def _solve_turnstile(self, page_url: str, site_key: str) -> str:
        if self.captcha_solver is None:
            raise RuntimeError("Grok protocol registration requires a captcha solver")
        return self.captcha_controller.solve(self.captcha_solver, page_url, site_key)

    def run(
        self,
        *,
        email: str,
        password: str | None = None,
        otp_callback: Optional[Callable[[], str]] = None,
    ) -> dict:
        if not otp_callback:
            raise RuntimeError("Grok protocol registration requires otp_callback")
        if not password:
            raise RuntimeError("Grok protocol registration requires password")

        with self.admission_controller.slot():
            result = self.client.register(
                email=email,
                password=password,
                receive_otp=otp_callback,
                solve_turnstile=self._solve_turnstile,
                progress=self._progress,
            )

        return {
            "email": result.email,
            "password": result.password,
            "given_name": result.given_name,
            "family_name": result.family_name,
            "sso": result.sso,
            "sso_rw": result.sso_rw,
            **dict(result.metadata or {}),
        }
