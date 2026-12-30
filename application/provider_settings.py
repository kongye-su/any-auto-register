from __future__ import annotations

from infrastructure.provider_settings_repository import ProviderSettingsRepository
from infrastructure.provider_test_runtime import probe_provider


class ProviderSettingsService:
    def __init__(self, repository: ProviderSettingsRepository | None = None):
        self.repository = repository or ProviderSettingsRepository()

    def list_settings(self, provider_type: str) -> list[dict]:
        items = self.repository.list_by_type(provider_type)
        return [self._serialize(item, definition) for item, definition in items]

    def save_setting(self, payload: dict) -> dict:
        item, definition = self.repository.save(
            definition_id=payload["definition_id"],
            display_name=str(payload.get("display_name") or ""),
            enabled=bool(payload.get("enabled", True)),
            is_default=bool(payload.get("is_default", False)),
            config=dict(payload.get("config") or {}),
            auth=dict(payload.get("auth") or {}),
        )
        return {
            "ok": True,
            "item": self._serialize(item, definition),
        }

    def delete_setting(self, definition_id: int) -> dict:
        return {"ok": self.repository.delete(definition_id)}

    def test_provider(self, provider_type: str, provider_key: str, config: dict, auth: dict) -> dict:
        return probe_provider(provider_type, provider_key, config, auth, self.repository)

    def get_captcha_policy(self) -> dict:
        browser_default = self.repository.get_default_provider_key("captcha")
        protocol_order = self.repository.get_enabled_captcha_order()
        return {
            "protocol_mode": "auto_first_enabled_remote",
            "protocol_order": protocol_order,
            "browser_mode": browser_default,
        }

    def _serialize(self, item, definition) -> dict:
        config = self.repository.with_field_defaults(definition, item.get_config(), category="config")
        auth = self.repository.with_field_defaults(definition, item.get_auth(), category="auth")
        return {
            "definition_id": item.definition_id,
            "provider_type": definition.provider_type,
            "provider_key": definition.provider_key,
            "display_name": item.display_name,
            "catalog_label": definition.label,
            "description": definition.description,
            "driver_type": definition.driver_type,
            "enabled": bool(item.enabled),
            "is_default": bool(item.is_default),
            "is_builtin": definition.is_builtin,
            "category": definition.category,
            "fields": definition.get_fields(),
            "config": config,
            "auth": auth,
            "auth_preview": {key: self._preview_secret(value) for key, value in auth.items()},
        }

    @staticmethod
    def _preview_secret(value: str) -> str:
        text = str(value or "")
        if not text:
            return ""
        if len(text) <= 10:
            return text
        return f"{text[:6]}...{text[-4:]}"
