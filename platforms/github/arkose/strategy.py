"""Arkose strategy interface."""
from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any, Callable

from .models import ArkoseSolveResult


class ArkoseStrategy(ABC):
    @abstractmethod
    def solve(
        self,
        page: Any,
        *,
        log_fn: Callable[[str], None],
        executor_type: str = "headed",
    ) -> ArkoseSolveResult:
        raise NotImplementedError
