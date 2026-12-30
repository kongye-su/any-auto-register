from __future__ import annotations

import traceback

from core.db import ProviderDefinitionModel
from infrastructure.provider_factory import create_configured_provider
from infrastructure.provider_definitions_repository import ProviderDefinitionsRepository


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
