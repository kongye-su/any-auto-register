from __future__ import annotations

import traceback

from app.providers.provider_factory import create_configured_provider
from db.database import ProviderDefinitionModel
from db.provider_definitions_repository import ProviderDefinitionsRepository
from db.provider_settings_repository import ProviderSettingsRepository
from providers import get_provider_class


def probe_provider(
    provider_type: str, provider_key: str, config: dict, auth: dict,
) -> dict:
    definition = ProviderDefinitionsRepository().get_by_key(provider_type, provider_key)
    if not definition:
        return {"ok": False, "error": f"未找到 provider 定义: {provider_key}"}

    extra = {**config, **auth}
    if provider_type == "mailbox":
        return _test_mailbox(definition, extra)
    if provider_type == "proxy":
        return _test_proxy(definition, extra)

    messages = {
        "captcha": "验证码服务暂不支持在线测试，请在注册任务中验证",
        "vision": "视觉服务已配置；实际图像投票会在 GitHub 注册任务中验证",
        "sms": "接码服务暂不支持在线测试，请在注册任务中验证",
    }
    if provider_type in messages:
        return {"ok": True, "message": messages[provider_type]}
    return {"ok": False, "error": f"不支持测试的 provider 类型: {provider_type}"}


def _test_proxy(definition: ProviderDefinitionModel, extra: dict) -> dict:
    try:
        provider = create_configured_provider(definition, extra)
        proxy_url = provider.get_proxy()
        if not proxy_url:
            return {"ok": False, "error": "代理配置有效，但未返回可用代理"}
        return {"ok": True, "message": "代理配置测试成功", "proxy": proxy_url}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


def _test_mailbox(definition: ProviderDefinitionModel, extra: dict) -> dict:
    try:
        mailbox = create_configured_provider(definition, extra)

        if hasattr(mailbox, "peek_email"):
            email = mailbox.peek_email()
            return {
                "ok": True,
                "message": f"测试成功！可用邮箱: {email}",
                "email": email,
            }

        account = mailbox.acquire_mailbox()
        return {
            "ok": True,
            "message": f"测试成功！生成邮箱: {account.email}",
            "email": account.email,
        }
    except Exception as exc:
        return {
            "ok": False,
            "error": f"测试失败: {str(exc)}",
            "detail": traceback.format_exc()[-500:],
        }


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
        return probe_provider(provider_type, provider_key, config, auth)

    def list_instant_mail_domains(self) -> list[dict]:
        mailbox_class = get_provider_class("mailbox", "instant_mail_api")
        if mailbox_class is None:
            raise RuntimeError("Instant Mail provider 未注册")
        return mailbox_class.list_domain_options()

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
