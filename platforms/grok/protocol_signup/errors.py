from __future__ import annotations

from typing import Any


class GrokProtocolError(RuntimeError):
    def __init__(
        self,
        message: str,
        *,
        stage: str,
        code: str,
        retryable: bool = False,
        diagnostics: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.stage = stage
        self.code = code
        self.retryable = bool(retryable)
        self.diagnostics = dict(diagnostics or {})

    def as_dict(self) -> dict[str, Any]:
        return {
            "stage": self.stage,
            "code": self.code,
            "retryable": self.retryable,
            "diagnostics": dict(self.diagnostics),
        }
