from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from api.provider_definitions import ProviderField
from api.schemas import ErrorDetail, OkResponse
from app.providers.provider_settings import ProviderSettingsService

router = APIRouter(tags=["provider-settings"])
service = ProviderSettingsService()


class InstantMailDomain(BaseModel):
    value: str = Field(description="邮箱域名值")
    label: str = Field(description="邮箱域名展示标签")


@router.get(
    "/providers/mailbox/instant-mail/domains", response_model=list[InstantMailDomain],
    responses={502: {"model": ErrorDetail}}, summary="获取 Instant Mail 可用邮箱域名列表",
)
def get_instant_mail_domains():
    try:
        return service.list_instant_mail_domains()
    except Exception as exc:
        raise HTTPException(502, f"获取 Instant Mail 动态域名失败: {exc}") from exc


class ProviderSettingUpdateRequest(BaseModel):
    display_name: str = Field(default="", description="自定义展示名称")
    enabled: bool = Field(default=True, description="是否启用该 Provider")
    is_default: bool = Field(default=False, description="是否设为当前服务域默认 Provider")
    config: dict[str, str] = Field(default_factory=dict, description="非敏感配置项键值对")
    auth: dict[str, str] = Field(default_factory=dict, description="敏感鉴权配置项键值对")


class ProviderSettingCreateRequest(ProviderSettingUpdateRequest):
    definition_id: int = Field(description="关联的 Provider 定义 ID")


class ProviderSettingResponse(BaseModel):
    definition_id: int = Field(description="关联的 Provider 定义 ID")
    provider_type: str = Field(description="服务域类型")
    provider_key: str = Field(description="Provider 标识键")
    display_name: str = Field(description="展示名称")
    catalog_label: str = Field(description="目录默认名称")
    description: str = Field(description="Provider 说明")
    driver_type: str = Field(description="驱动类型")
    enabled: bool = Field(description="是否启用")
    is_default: bool = Field(description="是否为默认 Provider")
    is_builtin: bool = Field(description="是否为内置 Provider")
    category: str = Field(description="分类标签")
    fields: list[ProviderField] = Field(description="字段元数据列表")
    config: dict[str, str] = Field(description="非敏感配置项")
    auth: dict[str, str] = Field(description="敏感鉴权配置项")
    auth_preview: dict[str, str] = Field(description="脱敏后的鉴权预览值")


class SavedProviderSetting(OkResponse):
    item: ProviderSettingResponse = Field(description="保存后的 Provider 配置详情")


@router.get(
    "/provider-settings", response_model=list[ProviderSettingResponse], response_model_exclude_unset=True,
    summary="获取指定服务域的 Provider 配置列表",
)
def list_provider_settings(provider_type: str):
    return service.list_settings(provider_type)


@router.post(
    "/provider-settings", status_code=201, response_model=SavedProviderSetting, response_model_exclude_unset=True,
    responses={400: {"model": ErrorDetail}}, summary="创建 Provider 实例配置",
)
def create_provider_setting(body: ProviderSettingCreateRequest):
    return _save_setting(body.definition_id, body)


@router.put(
    "/provider-settings/{definition_id}", response_model=SavedProviderSetting, response_model_exclude_unset=True,
    responses={400: {"model": ErrorDetail}}, summary="更新指定 Provider 实例配置",
)
def save_provider_setting(definition_id: int, body: ProviderSettingUpdateRequest):
    return _save_setting(definition_id, body)


def _save_setting(definition_id: int, body: ProviderSettingUpdateRequest):
    try:
        return service.save_setting({**body.model_dump(), "definition_id": definition_id})
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


@router.delete(
    "/provider-settings/{definition_id}", response_model=OkResponse, responses={404: {"model": ErrorDetail}},
    summary="删除指定 Provider 实例配置",
)
def delete_provider_setting(definition_id: int):
    result = service.delete_setting(definition_id)
    if not result["ok"]:
        raise HTTPException(404, "provider setting 不存在")
    return result


class ProviderTestRequest(BaseModel):
    provider_type: str = Field(description="服务域类型")
    provider_key: str = Field(description="Provider 标识键")
    config: dict[str, str] = Field(default_factory=dict, description="待测试的非敏感配置")
    auth: dict[str, str] = Field(default_factory=dict, description="待测试的敏感鉴权配置")


class ProviderTestSuccess(BaseModel):
    ok: Literal[True] = Field(description="测试通过（固定 true）")
    message: str = Field(description="成功提示消息")
    email: str | None = Field(default=None, description="邮箱测试时分配到的示例邮箱")
    proxy: str | None = Field(default=None, description="代理测试时获取到的示例代理")


class ProviderTestFailure(BaseModel):
    ok: Literal[False] = Field(description="测试失败（固定 false）")
    error: str = Field(description="失败摘要")
    detail: str | None = Field(default=None, description="失败详情")


@router.post(
    "/provider-settings/tests", response_model=ProviderTestSuccess | ProviderTestFailure,
    response_model_exclude_unset=True, summary="测试 Provider 配置连通性",
)
def test_provider(body: ProviderTestRequest):
    return service.test_provider(body.provider_type, body.provider_key, body.config, body.auth)
