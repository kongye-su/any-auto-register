from __future__ import annotations

import traceback

from core.base_mailbox import MAILBOX_FACTORY_REGISTRY
from infrastructure.provider_definitions_repository import ProviderDefinitionsRepository
from infrastructure.provider_settings_repository import ProviderSettingsRepository
from providers.registry import create_provider, load_all


def probe_provider(
    provider_type: str, provider_key: str, config: dict, auth: dict, repository: ProviderSettingsRepository,
) -> dict:
    definition = ProviderDefinitionsRepository().get_by_key(provider_type, provider_key)
    if not definition:
        return {"ok": False, "error": f"未找到 provider 定义: {provider_key}"}

    extra = repository.with_field_defaults(definition, {**config, **auth})
    driver_type = definition.driver_type or provider_key
    if provider_type == "mailbox":
        return _test_mailbox(driver_type, extra, definition)
    if provider_type == "proxy":
        return _test_proxy(driver_type, extra)

    messages = {
        "captcha": "验证码服务暂不支持在线测试，请在注册任务中验证",
        "vision": "视觉服务已配置；实际图像投票会在 GitHub 注册任务中验证",
        "sms": "接码服务暂不支持在线测试，请在注册任务中验证",
    }
    if provider_type in messages:
        return {"ok": True, "message": messages[provider_type]}
    return {"ok": False, "error": f"不支持测试的 provider 类型: {provider_type}"}


def _test_proxy(driver_type: str, extra: dict) -> dict:
    try:
        load_all()
        provider = create_provider("proxy", driver_type, extra)
        proxy_url = provider.get_proxy()
        if not proxy_url:
            return {"ok": False, "error": "代理配置有效，但未返回可用代理"}
        return {"ok": True, "message": "代理配置测试成功", "proxy": proxy_url}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


def _test_mailbox(driver_type: str, extra: dict, definition) -> dict:
    """尝试用给定配置创建一个邮箱，验证配置是否正确。"""
    factory = MAILBOX_FACTORY_REGISTRY.get(driver_type)
    if not factory:
        return {"ok": False, "error": f"未找到邮箱驱动: {driver_type}"}

    try:
        if driver_type in ("generic_http_mailbox", "generic_http"):
            pipeline_config = definition.get_metadata()
            mailbox = factory(extra, None, pipeline_config=pipeline_config)
        else:
            mailbox = factory(extra, None)

        if hasattr(mailbox, "peek_email"):
            email = mailbox.peek_email()
            return {
                "ok": True,
                "message": f"测试成功！可用邮箱: {email}",
                "email": email,
            }

        account = mailbox.get_email()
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
