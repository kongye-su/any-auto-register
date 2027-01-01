from __future__ import annotations

from fastapi import APIRouter
from pydantic import BaseModel, Field

from app.system.config import ConfigService

router = APIRouter(prefix="/config", tags=["config"])
service = ConfigService()


class ConfigUpdateRequest(BaseModel):
    data: dict[str, str] = Field(default_factory=dict, description="待更新的配置键值对")


class ConfigUpdateResponse(BaseModel):
    ok: bool = Field(description="更新是否成功")
    updated: dict[str, str] = Field(description="实际生效的配置键值对")


class ConfigOptionsResponse(BaseModel):
    mailbox_providers: list[dict[str, object]] = Field(description="可用邮箱 Provider 选项")
    captcha_providers: list[dict[str, object]] = Field(description="可用验证码 Provider 选项")
    sms_providers: list[dict[str, object]] = Field(description="可用接码 Provider 选项")
    vision_providers: list[dict[str, object]] = Field(description="可用视觉 Provider 选项")
    proxy_providers: list[dict[str, object]] = Field(description="可用代理 Provider 选项")
    mailbox_drivers: list[dict[str, object]] = Field(description="邮箱驱动模板列表")
    captcha_drivers: list[dict[str, object]] = Field(description="验证码驱动模板列表")
    sms_drivers: list[dict[str, object]] = Field(description="接码驱动模板列表")
    vision_drivers: list[dict[str, object]] = Field(description="视觉驱动模板列表")
    proxy_drivers: list[dict[str, object]] = Field(description="代理驱动模板列表")
    captcha_policy: dict[str, object] = Field(description="验证码求解策略选项")
    mailbox_settings: list[dict[str, object]] = Field(description="邮箱 Provider 当前配置列表")
    captcha_settings: list[dict[str, object]] = Field(description="验证码 Provider 当前配置列表")
    sms_settings: list[dict[str, object]] = Field(description="接码 Provider 当前配置列表")
    vision_settings: list[dict[str, object]] = Field(description="视觉 Provider 当前配置列表")
    proxy_settings: list[dict[str, object]] = Field(description="代理 Provider 当前配置列表")
    executor_options: list[dict[str, object]] = Field(description="注册执行器类型选项")
    identity_mode_options: list[dict[str, object]] = Field(description="注册身份模式选项")
    oauth_provider_options: list[dict[str, object]] = Field(description="OAuth 提供方选项")


@router.get("", response_model=dict[str, str], summary="获取全局应用配置", tags=["config"])
def get_config():
    return service.get_config()


@router.get("/options", response_model=ConfigOptionsResponse, summary="获取配置可选项与元数据", tags=["config"])
def get_config_options():
    return service.get_options()


@router.put("", response_model=ConfigUpdateResponse, summary="更新全局应用配置", tags=["config"])
def update_config(body: ConfigUpdateRequest):
    return service.update_config(body.data)
