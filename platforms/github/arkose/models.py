"""Shared Arkose result models."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(slots=True)
class ArkoseSolveResult:
    status: str
    variant: str = ""
    rounds: int = 0
    selected_answer: int | None = None
    provider_votes: dict[str, Any] = field(default_factory=dict)
    artifacts: dict[str, Any] = field(default_factory=dict)
    error_code: str = ""
    message: str = ""
