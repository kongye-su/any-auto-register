"""OpenAI-compatible vision chat completions client."""
from __future__ import annotations

import base64
import re
from typing import Any

from providers.vision.base import BaseVision
from core.tls import insecure_request
from providers.registry import register_provider

_ANSWER_PATTERNS = (
    re.compile(r"(?im)\bANSWER\s*[:=]\s*(\d+)\b"),
    re.compile(r"(?im)\boption\s*[#:]?\s*(\d+)\b"),
    re.compile(r"(?im)\bchoice\s*[#:]?\s*(\d+)\b"),
    re.compile(r"(?m)^\s*(\d+)\s*$"),
)


def parse_vision_answer(text: str) -> int | None:
    raw = str(text or "").strip()
    if not raw:
        return None
    for pattern in _ANSWER_PATTERNS:
        match = pattern.search(raw)
        if not match:
            continue
        try:
            value = int(match.group(1))
        except Exception:
            continue
        if value > 0:
            return value
    # Fallback: last standalone positive integer in the response.
    numbers = re.findall(r"\b(\d+)\b", raw)
    for token in reversed(numbers):
        try:
            value = int(token)
        except Exception:
            continue
        if value > 0:
            return value
    return None


def _as_data_url(image_b64: str) -> str:
    payload = str(image_b64 or "").strip()
    if payload.startswith("data:"):
        return payload
    # Detect simple PNG/JPEG signatures when possible.
    try:
        raw = base64.b64decode(payload[:64] + "==", validate=False)
    except Exception:
        raw = b""
    mime = "image/png"
    if raw.startswith(b"\xff\xd8\xff"):
        mime = "image/jpeg"
    return f"data:{mime};base64,{payload}"


@register_provider("vision", "openai_compatible_vision")
class OpenAICompatibleVision(BaseVision):
    def __init__(
        self,
        *,
        base_url: str,
        api_key: str,
        model: str,
        priority: int = 100,
        timeout: float = 30.0,
        provider_key: str = "",
    ):
        self.base_url = str(base_url or "").rstrip("/")
        self.api_key = str(api_key or "").strip()
        self.model = str(model or "").strip()
        self.priority = int(priority or 100)
        self.timeout = float(timeout or 30.0)
        self.provider_key = str(provider_key or "")

    @classmethod
    def from_config(cls, config: dict) -> "OpenAICompatibleVision":
        base_url = str(config.get("vision_base_url") or config.get("base_url") or "").strip()
        api_key = str(config.get("vision_api_key") or config.get("api_key") or "").strip()
        model = str(config.get("vision_model") or config.get("model") or "").strip()
        if not base_url:
            raise RuntimeError("Vision base URL is not configured")
        if not api_key:
            raise RuntimeError("Vision API key is not configured")
        if not model:
            raise RuntimeError("Vision model is not configured")
        priority = int(config.get("vision_priority") or config.get("priority") or 100)
        timeout = float(config.get("vision_timeout") or config.get("timeout") or 30)
        return cls(
            base_url=base_url,
            api_key=api_key,
            model=model,
            priority=priority,
            timeout=timeout,
            provider_key=str(config.get("provider_key") or ""),
        )

    def answer_images(
        self,
        *,
        prompt: str,
        images: list[str],
        timeout: float | None = None,
    ) -> dict[str, Any]:
        import requests

        if not images:
            return {"answer": None, "raw": "", "error": "no_images"}

        content: list[dict[str, Any]] = [{"type": "text", "text": str(prompt or "")}]
        for image in images:
            content.append(
                {
                    "type": "image_url",
                    "image_url": {"url": _as_data_url(image)},
                }
            )

        endpoint = f"{self.base_url}/chat/completions"
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        payload = {
            "model": self.model,
            "messages": [{"role": "user", "content": content}],
            "temperature": 0,
        }
        request_timeout = float(timeout if timeout is not None else self.timeout)
        try:
            response = insecure_request(
                requests.post,
                endpoint,
                headers=headers,
                json=payload,
                timeout=request_timeout,
            )
            data = response.json()
        except Exception as exc:
            return {"answer": None, "raw": "", "error": f"request_failed:{exc}"}

        try:
            raw = (
                data.get("choices", [{}])[0]
                .get("message", {})
                .get("content", "")
            )
        except Exception:
            raw = ""
        if isinstance(raw, list):
            # Some gateways return content parts.
            parts = []
            for item in raw:
                if isinstance(item, dict):
                    parts.append(str(item.get("text") or ""))
                else:
                    parts.append(str(item))
            raw = "\n".join(part for part in parts if part)
        raw_text = str(raw or "")
        answer = parse_vision_answer(raw_text)
        if answer is None:
            return {"answer": None, "raw": raw_text, "error": "no_answer"}
        return {"answer": answer, "raw": raw_text, "error": ""}
