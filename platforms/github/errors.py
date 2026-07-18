"""Stable error codes for GitHub registration and status checks."""
from __future__ import annotations


class GithubError(Exception):
    """Base error with a non-sensitive stable code."""

    code = "github.error"

    def __init__(self, message: str = "", *, code: str | None = None):
        self.code = str(code or self.code)
        text = str(message or self.code).strip() or self.code
        super().__init__(text)


class GithubRetryableError(GithubError):
    """Errors that may be retried with a new browser session or form action."""

    retryable = True


class GithubFatalError(GithubError):
    """Errors that should fail the current account/email immediately."""

    retryable = False


class GithubEmailRejected(GithubFatalError):
    code = "github.email_rejected"


class GithubUsernameExhausted(GithubFatalError):
    code = "github.username_exhausted"


class GithubCaptchaNotLoaded(GithubRetryableError):
    code = "github.captcha_not_loaded"


class GithubCaptchaVariantSkipped(GithubRetryableError):
    code = "github.captcha_variant_skipped"


class GithubCaptchaTimeout(GithubRetryableError):
    code = "github.captcha_timeout"


class GithubCaptchaFailed(GithubRetryableError):
    code = "github.captcha_failed"


class GithubOtpTimeout(GithubFatalError):
    code = "github.otp_timeout"


class GithubSessionMissing(GithubRetryableError):
    code = "github.session_missing"


class GithubNetworkError(GithubRetryableError):
    code = "github.network_error"


class TemporaryUpstreamError(GithubError):
    """Status-check temporary upstream failure; must not mark account invalid."""

    code = "github.status_unknown"

    def __init__(self, code: str = "network_error"):
        normalized = str(code or "network_error").strip() or "network_error"
        if not normalized.startswith("github."):
            normalized = f"github.{normalized}"
        super().__init__(normalized, code=normalized)
