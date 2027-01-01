from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field, PositiveInt

from api.schemas import ErrorDetail, OkResponse
from app.providers.provider_definitions import ProviderDefinitionsService

router = APIRouter(prefix="/provider-definitions", tags=["provider-definitions"])
service = ProviderDefinitionsService()


class ProviderDefinitionRequest(BaseModel):
    provider_type: str = Field(description="服务域类型（mailbox/sms/captcha/proxy/vision）")
    provider_key: str = Field(description="Provider 唯一标识键")
    label: str = Field(description="展示名称")
    description: str = Field(default="", description="说明描述")
    driver_type: str = Field(description="底层驱动类型标识")
    metadata: dict[str, object] = Field(default_factory=dict, description="驱动扩展元数据")


class ProviderField(BaseModel, extra="allow"):
    key: str = Field(description="配置字段键名")
    label: str = Field(description="字段展示标签")
    type: str | None = Field(default=None, description="前端表单控件类型")
    category: str | None = Field(default=None, description="字段分组（如 auth/identity）")
    secret: bool | None = Field(default=None, description="是否为敏感凭据字段")
    default_value: str | None = Field(default=None, description="默认值")
    placeholder: str | None = Field(default=None, description="输入提示占位符")
    hint: str | None = Field(default=None, description="字段帮助说明")
    options: list[dict[str, str]] | None = Field(default=None, description="静态下拉选项列表")
    asyncUrl: str | None = Field(default=None, description="异步拉取下拉选项的后端 API 路径")
    asyncValueKey: str | None = Field(default=None, description="异步选项值字段名")
    asyncLabelKey: str | None = Field(default=None, description="异步选项展示字段名")


class ProviderDriverResponse(BaseModel):
    provider_type: str = Field(description="服务域类型")
    provider_key: str = Field(description="默认 Provider 键")
    label: str = Field(description="驱动展示名称")
    description: str = Field(description="驱动说明")
    driver_type: str = Field(description="驱动类型标识")
    fields: list[ProviderField] = Field(description="表单配置字段定义列表")


class ProviderDefinitionResponse(ProviderDriverResponse):
    id: int = Field(description="Provider 定义 ID")
    value: str = Field(description="下拉值标识")
    is_builtin: bool = Field(description="是否为内置定义")
    category: str = Field(description="分类标签")
    metadata: dict[str, object] = Field(description="扩展元数据")


class SavedProviderDefinition(OkResponse):
    item: ProviderDefinitionResponse = Field(description="保存后的 Provider 定义详情")


@router.get(
    "", response_model=list[ProviderDefinitionResponse], response_model_exclude_unset=True,
    summary="获取指定服务域的 Provider 定义列表",
)
def list_provider_definitions(provider_type: str):
    return service.list_definitions(provider_type)


@router.get(
    "/drivers", response_model=list[ProviderDriverResponse], response_model_exclude_unset=True,
    summary="获取指定服务域的驱动模板列表",
)
def list_provider_drivers(provider_type: str):
    return service.list_driver_templates(provider_type)


@router.post(
    "", status_code=201, response_model=SavedProviderDefinition, response_model_exclude_unset=True,
    summary="新增自定义 Provider 定义",
)
def create_provider_definition(body: ProviderDefinitionRequest):
    return service.save_definition(body.model_dump())


@router.put(
    "/{definition_id}", response_model=SavedProviderDefinition, response_model_exclude_unset=True,
    responses={404: {"model": ErrorDetail}}, summary="更新指定 Provider 定义",
)
def save_provider_definition(definition_id: PositiveInt, body: ProviderDefinitionRequest):
    try:
        return service.save_definition({**body.model_dump(), "id": definition_id})
    except ValueError as exc:
        raise HTTPException(404, str(exc)) from exc


@router.delete(
    "/{definition_id}", response_model=OkResponse, responses={404: {"model": ErrorDetail}},
    summary="删除指定 Provider 定义",
)
def delete_provider_definition(definition_id: int):
    result = service.delete_definition(definition_id)
    if not result["ok"]:
        raise HTTPException(404, "provider definition 不存在")
    return result
