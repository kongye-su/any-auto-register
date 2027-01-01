from __future__ import annotations

from fastapi import APIRouter
from pydantic import BaseModel, Field

from app.platforms.platforms import PlatformsService

router = APIRouter(prefix="/platforms", tags=["platforms"])
service = PlatformsService()


class PlatformOptionResponse(BaseModel):
    value: str = Field(description="选项值")
    label: str = Field(description="选项展示文案")


class PlatformResponse(BaseModel):
    name: str = Field(description="平台唯一标识")
    display_name: str = Field(description="平台展示名称")
    version: str = Field(description="平台插件版本")
    allowed_plans: list[str] = Field(description="支持的订阅套餐列表")
    supported_executors: list[str] = Field(description="支持的执行器类型列表")
    supported_identity_modes: list[str] = Field(description="支持的身份模式列表")
    supported_oauth_providers: list[str] = Field(description="支持的 OAuth 提供方列表")
    supported_executor_options: list[PlatformOptionResponse] = Field(description="执行器下拉选项")
    supported_identity_mode_options: list[PlatformOptionResponse] = Field(description="身份模式下拉选项")
    supported_oauth_provider_options: list[PlatformOptionResponse] = Field(description="OAuth 提供方下拉选项")


@router.get("", response_model=list[PlatformResponse], summary="获取已注册平台列表")
def list_platforms():
    return service.list_platforms()
