"""Vision model provider contract."""
from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any


class BaseVision(ABC):
    """Vision provider that answers multi-image multiple-choice questions."""

    provider_key: str = ""
    priority: int = 100
    model: str = ""

    @abstractmethod
    def answer_images(
        self,
        *,
        prompt: str,
        images: list[str],
        timeout: float | None = None,
    ) -> dict[str, Any]:
        """Return {"answer": int|None, "raw": str, "error": str}.

        images are base64-encoded PNG/JPEG payloads without data-url prefixes.
        answer is a 1-based option index when available.
        """
        raise NotImplementedError
