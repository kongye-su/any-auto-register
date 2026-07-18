"""Vision model provider base and factory helpers."""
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


def _definition_auth_fields(definition) -> list[str]:
    if not definition:
        return []
    return [
        str(field.get("key") or "")
        for field in definition.get_fields()
        if str(field.get("category") or "") == "auth" and str(field.get("key") or "")
    ]


def has_vision_configured(provider_key: str, extra: dict | None = None) -> bool:
    from infrastructure.provider_definitions_repository import ProviderDefinitionsRepository
    from infrastructure.provider_settings_repository import ProviderSettingsRepository

    key = str(provider_key or "").strip()
    if not key:
        return False
    definition = ProviderDefinitionsRepository().get_by_key("vision", key)
    if not definition or not definition.enabled:
        return False
    merged = ProviderSettingsRepository().resolve_runtime_settings("vision", key, extra or {})
    auth_fields = _definition_auth_fields(definition)
    if not auth_fields:
        # Require at least an API key style field when no explicit auth category.
        for field in definition.get_fields():
            if field.get("secret") and str(merged.get(str(field.get("key") or ""), "")).strip():
                return True
        return any(str(merged.get(str(field.get("key") or ""), "")).strip() for field in definition.get_fields())
    return any(str(merged.get(field_key, "")).strip() for field_key in auth_fields)


def create_vision_provider(provider_key: str, extra: dict | None = None) -> BaseVision:
    from infrastructure.provider_definitions_repository import ProviderDefinitionsRepository
    from infrastructure.provider_settings_repository import ProviderSettingsRepository
    from providers.registry import create_provider

    key = str(provider_key or "").strip()
    definition = ProviderDefinitionsRepository().get_by_key("vision", key)
    if not definition or not definition.enabled:
        raise RuntimeError(f"Vision provider missing or disabled: {key}")
    merged = ProviderSettingsRepository().resolve_runtime_settings("vision", key, extra or {})
    driver_type = str(definition.driver_type or key).strip()
    provider = create_provider("vision", driver_type, merged)
    provider.provider_key = key
    return provider


def list_enabled_vision_providers(extra: dict | None = None) -> list[BaseVision]:
    """Create all enabled and fully configured vision providers, ordered by priority."""
    from infrastructure.provider_settings_repository import ProviderSettingsRepository

    providers: list[BaseVision] = []
    for item in ProviderSettingsRepository().list_enabled("vision"):
        key = str(item.provider_key or "").strip()
        if not key or not has_vision_configured(key, extra):
            continue
        try:
            providers.append(create_vision_provider(key, extra))
        except Exception:
            continue
    providers.sort(key=lambda provider: (int(getattr(provider, "priority", 100) or 100), str(getattr(provider, "provider_key", ""))))
    return providers
