from __future__ import annotations

from fastapi import APIRouter
from pydantic import BaseModel, Field

from app.system.config import ConfigService

router = APIRouter(prefix="/config", tags=["config"])
service = ConfigService()


class ConfigUpdateRequest(BaseModel):
    data: dict[str, str] = Field(default_factory=dict)


class ConfigUpdateResponse(BaseModel):
    ok: bool
    updated: dict[str, str]


class ConfigOptionsResponse(BaseModel):
    mailbox_providers: list[dict[str, object]]
    captcha_providers: list[dict[str, object]]
    sms_providers: list[dict[str, object]]
    vision_providers: list[dict[str, object]]
    proxy_providers: list[dict[str, object]]
    mailbox_drivers: list[dict[str, object]]
    captcha_drivers: list[dict[str, object]]
    sms_drivers: list[dict[str, object]]
    vision_drivers: list[dict[str, object]]
    proxy_drivers: list[dict[str, object]]
    captcha_policy: dict[str, object]
    mailbox_settings: list[dict[str, object]]
    captcha_settings: list[dict[str, object]]
    sms_settings: list[dict[str, object]]
    vision_settings: list[dict[str, object]]
    proxy_settings: list[dict[str, object]]
    executor_options: list[dict[str, object]]
    identity_mode_options: list[dict[str, object]]
    oauth_provider_options: list[dict[str, object]]


@router.get("", response_model=dict[str, str], summary="Get application configuration", tags=["config"])
def get_config():
    return service.get_config()


@router.get("/options", response_model=ConfigOptionsResponse, summary="Get configuration options", tags=["config"])
def get_config_options():
    return service.get_options()


@router.put("", response_model=ConfigUpdateResponse, summary="Update application configuration", tags=["config"])
def update_config(body: ConfigUpdateRequest):
    return service.update_config(body.data)
