from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.providers.provider_settings import ProviderSettingsService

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
    return service.test_provider(body.provider_type, body.provider_key, body.config, body.auth)
