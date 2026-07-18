"""Manual headed Arkose strategy for phase 1."""
from __future__ import annotations

import time
from typing import Any, Callable

from platforms.github.arkose.models import ArkoseSolveResult
from platforms.github.arkose.strategy import ArkoseStrategy
from platforms.github.errors import GithubCaptchaFailed, GithubCaptchaTimeout

DEFAULT_MANUAL_TIMEOUT_SECONDS = 300


def _page_text(page: Any) -> str:
    try:
        return str(page.locator("body").inner_text(timeout=1000) or "")
    except Exception:
        try:
            return str(page.content() or "")
        except Exception:
            return ""


def detect_arkose_frame(page: Any) -> bool:
    try:
        frames = list(getattr(page, "frames", []) or [])
    except Exception:
        frames = []
    for frame in frames:
        url = str(getattr(frame, "url", "") or "").lower()
        name = str(getattr(frame, "name", "") or "").lower()
        if any(token in url or token in name for token in ("arkose", "funcaptcha", "octocaptcha")):
            return True
    try:
        if page.query_selector(
            'iframe[src*="arkose"], iframe[src*="funcaptcha"], iframe[src*="octocaptcha"], #funcaptcha, [data-callback*="arkose"]'
        ):
            return True
    except Exception:
        pass
    return False


def detect_otp_page(page: Any) -> bool:
    selectors = [
        'input[name="otp"]',
        'input[autocomplete="one-time-code"]',
        'input[inputmode="numeric"]',
    ]
    for selector in selectors:
        try:
            if page.query_selector(selector):
                return True
        except Exception:
            continue
    text = _page_text(page).lower()
    return any(
        token in text
        for token in ("launch code", "enter the code", "verification code", "one-time code")
    )


class ManualArkoseStrategy(ArkoseStrategy):
    def __init__(self, timeout_seconds: int = DEFAULT_MANUAL_TIMEOUT_SECONDS):
        self.timeout_seconds = max(int(timeout_seconds or DEFAULT_MANUAL_TIMEOUT_SECONDS), 1)

    def solve(
        self,
        page: Any,
        *,
        log_fn: Callable[[str], None],
        executor_type: str = "headed",
    ) -> ArkoseSolveResult:
        if str(executor_type or "").strip().lower() != "headed":
            raise GithubCaptchaFailed(
                "GitHub phase-1 Arkose requires headed browser for manual solving",
                code="github.captcha_failed",
            )

        if detect_otp_page(page) and not detect_arkose_frame(page):
            return ArkoseSolveResult(status="solved", message="otp_ready")

        if not detect_arkose_frame(page):
            return ArkoseSolveResult(
                status="failed",
                error_code="github.captcha_not_loaded",
                message="arkose_not_found",
            )

        log_fn(
            "GitHub Arkose detected. Complete the captcha in the visible browser window; "
            "the task will continue automatically after verification."
        )
        deadline = time.time() + self.timeout_seconds
        while time.time() < deadline:
            if detect_otp_page(page):
                log_fn("Arkose passed; OTP page is ready")
                return ArkoseSolveResult(status="solved", message="otp_ready")
            if not detect_arkose_frame(page):
                log_fn("Arkose frame disappeared")
                return ArkoseSolveResult(status="solved", message="frame_gone")
            time.sleep(1.0)

        raise GithubCaptchaTimeout(
            f"Manual Arkose timed out after {self.timeout_seconds}s",
            code="github.captcha_timeout",
        )
