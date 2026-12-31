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
    value: str
    label: str


@router.get(
    "/providers/mailbox/instant-mail/domains", response_model=list[InstantMailDomain],
    responses={502: {"model": ErrorDetail}}, summary="List Instant Mail domains",
)
def get_instant_mail_domains():
    try:
        return service.list_instant_mail_domains()
    except Exception as exc:
        raise HTTPException(502, f"获取 Instant Mail 动态域名失败: {exc}") from exc


class ProviderSettingUpdateRequest(BaseModel):
    display_name: str = ""
    enabled: bool = True
    is_default: bool = False
    config: dict[str, str] = Field(default_factory=dict)
    auth: dict[str, str] = Field(default_factory=dict)


class ProviderSettingCreateRequest(ProviderSettingUpdateRequest):
    definition_id: int


class ProviderSettingResponse(BaseModel):
    definition_id: int
    provider_type: str
    provider_key: str
    display_name: str
    catalog_label: str
    description: str
    driver_type: str
    enabled: bool
    is_default: bool
    is_builtin: bool
    category: str
    fields: list[ProviderField]
    config: dict[str, str]
    auth: dict[str, str]
    auth_preview: dict[str, str]


class SavedProviderSetting(OkResponse):
    item: ProviderSettingResponse


@router.get(
    "/provider-settings", response_model=list[ProviderSettingResponse], response_model_exclude_unset=True,
    summary="List provider settings",
)
def list_provider_settings(provider_type: str):
    return service.list_settings(provider_type)


@router.post(
    "/provider-settings", status_code=201, response_model=SavedProviderSetting, response_model_exclude_unset=True,
    responses={400: {"model": ErrorDetail}}, summary="Create provider setting",
)
def create_provider_setting(body: ProviderSettingCreateRequest):
    return _save_setting(body.definition_id, body)


@router.put(
    "/provider-settings/{definition_id}", response_model=SavedProviderSetting, response_model_exclude_unset=True,
    responses={400: {"model": ErrorDetail}}, summary="Update provider setting",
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
    summary="Delete provider setting",
)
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


class ProviderTestSuccess(BaseModel):
    ok: Literal[True]
    message: str
    email: str | None = None
    proxy: str | None = None


class ProviderTestFailure(BaseModel):
    ok: Literal[False]
    error: str
    detail: str | None = None


@router.post(
    "/provider-settings/tests", response_model=ProviderTestSuccess | ProviderTestFailure,
    response_model_exclude_unset=True, summary="Test provider configuration",
)
def test_provider(body: ProviderTestRequest):
    return service.test_provider(body.provider_type, body.provider_key, body.config, body.auth)
