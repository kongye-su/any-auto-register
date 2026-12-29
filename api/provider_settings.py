from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from application.provider_settings import ProviderSettingsService

router = APIRouter(prefix="/provider-settings", tags=["provider-settings"])
service = ProviderSettingsService()


@router.get("/instant-mail-domains")
def get_instant_mail_domains():
    """获取所有 Instant Mail 域名，并把后端标识编码进选项值。"""
    import requests

    def option(service_name: str, domain: str) -> dict:
        service_label = {"HD_GMAIL": "HD Gmail", "HD": "HD", "temp-mail": "temp-mail", "temp-mail-io": "temp-mail.io"}[service_name]
        return {"value": f"{service_name}::{domain}", "label": f"{domain}（{service_label}）"}

    domains = [
        option("temp-mail", "random.com"),
        option("HD", "gmail10p.com"),
        option("HD", "oletters.com"),
        option("HD", "oemails.com"),
        option("HD", "oegmail.com"),
        option("HD", "suiemail.com"),
        option("HD", "voewo.com"),
        option("HD", "yanemail.com"),
        option("HD_GMAIL", "gmail.com"),
    ]
    try:
        response = requests.get(
            "https://api.internal.temp-mail.io/api/v4/domains",
            headers={
                "accept": "application/json, text/plain, */*",
                "application-name": "web",
                "application-version": "2.2.29",
                "origin": "https://temp-mail.io",
                "referer": "https://temp-mail.io/",
            },
            timeout=15,
        )
        payload = response.json()
        if not response.ok:
            raise RuntimeError(f"HTTP {response.status_code}")
    except Exception as exc:
        raise HTTPException(502, f"获取 Instant Mail 动态域名失败: {exc}") from exc
    values = payload.get("domains", []) if isinstance(payload, dict) else []
    for item in values or []:
        value = str(item.get("name") if isinstance(item, dict) else item).strip()
        if value:
            domains.append(option("temp-mail-io", value))
    return domains


class ProviderSettingUpsertRequest(BaseModel):
    definition_id: int
    display_name: str = ""
    enabled: bool = True
    is_default: bool = False
    config: dict[str, str] = Field(default_factory=dict)
    auth: dict[str, str] = Field(default_factory=dict)


@router.get("")
def list_provider_settings(provider_type: str):
    return service.list_settings(provider_type)


@router.put("")
def save_provider_setting(body: ProviderSettingUpsertRequest):
    try:
        return service.save_setting(body.model_dump())
    except ValueError as exc:
        raise HTTPException(400, str(exc))


@router.post("")
def create_provider_setting(body: ProviderSettingUpsertRequest):
    try:
        return service.save_setting(body.model_dump())
    except ValueError as exc:
        raise HTTPException(400, str(exc))


@router.delete("/{definition_id}")
def delete_provider_setting(definition_id: int):
    result = service.delete_setting(definition_id)
    if not result["ok"]:
        raise HTTPException(404, "provider setting 不存在")
    return result


class ProviderTestRequest(BaseModel):
    provider_type: str
    provider_key: str
    config: dict[str, str] = Field(default_factory=dict)
    auth: dict[str, str] = Field(default_factory=dict)


@router.post("/test")
def test_provider(body: ProviderTestRequest):
    """测试 provider 配置是否正确 — 尝试创建/获取一个邮箱地址。"""
    from infrastructure.provider_definitions_repository import ProviderDefinitionsRepository

    definitions = ProviderDefinitionsRepository()
    definition = definitions.get_by_key(body.provider_type, body.provider_key)
    if not definition:
        return {"ok": False, "error": f"未找到 provider 定义: {body.provider_key}"}

    # Merge config + auth into a flat dict (same as runtime)
    extra = service.repository.with_field_defaults(definition, {**body.config, **body.auth})

    if body.provider_type == "mailbox":
        return _test_mailbox(definition.driver_type or body.provider_key, extra, definition)
    elif body.provider_type == "captcha":
        return {"ok": True, "message": "验证码服务暂不支持在线测试，请在注册任务中验证"}
    elif body.provider_type == "vision":
        return {"ok": True, "message": "视觉服务已配置；实际图像投票会在 GitHub 注册任务中验证"}
    elif body.provider_type == "sms":
        return {"ok": True, "message": "接码服务暂不支持在线测试，请在注册任务中验证"}
    elif body.provider_type == "proxy":
        try:
            from providers.registry import load_all, create_provider
            load_all()
            provider = create_provider("proxy", definition.driver_type or body.provider_key, extra)
            proxy_url = provider.get_proxy()
            if not proxy_url:
                return {"ok": False, "error": "代理配置有效，但未返回可用代理"}
            return {"ok": True, "message": "代理配置测试成功", "proxy": proxy_url}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}
    else:
        return {"ok": False, "error": f"不支持测试的 provider 类型: {body.provider_type}"}


def _test_mailbox(driver_type: str, extra: dict, definition) -> dict:
    """尝试用给定配置创建一个邮箱，验证配置是否正确。"""
    import traceback
    from core.base_mailbox import MAILBOX_FACTORY_REGISTRY

    factory = MAILBOX_FACTORY_REGISTRY.get(driver_type)
    if not factory:
        return {"ok": False, "error": f"未找到邮箱驱动: {driver_type}"}

    try:
        if driver_type in ("generic_http_mailbox", "generic_http"):
            pipeline_config = definition.get_metadata() if definition else {}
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
