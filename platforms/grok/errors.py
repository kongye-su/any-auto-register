from __future__ import annotations


class _StableCodeError(Exception):
    """An error whose public representation is a non-sensitive stable code."""

    def __init__(self, code: str):
        self.code = str(code)
        super().__init__(self.code)


class CredentialRejected(_StableCodeError):
    """The upstream rejected the supplied credential."""


class TemporaryUpstreamError(_StableCodeError):
    """The upstream could not provide a conclusive result."""


class EgressRejected(TemporaryUpstreamError):
    """The upstream rejected the current network egress."""


class ResponseParseError(TemporaryUpstreamError):
    """The upstream response did not match the bounded public contract."""
