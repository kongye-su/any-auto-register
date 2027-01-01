from __future__ import annotations

import io
from datetime import datetime
from typing import Any, Literal, Optional

from fastapi import APIRouter, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field, PositiveInt, model_validator

from api.schemas import DeletedCountResponse, ErrorDetail
from app.accounts.account_exports import AccountExportsService, ExportArtifact
from app.accounts.account_imports import AccountImportService
from app.accounts.accounts import (
    AccountCreateCommand, AccountDeleteCommand, AccountExportSelection, AccountQuery, AccountsService, AccountUpdateCommand,
)

router = APIRouter(prefix="/accounts", tags=["accounts"])
service = AccountsService()
exports_service = AccountExportsService()
imports_service = AccountImportService()


_EXPORT_FORMATS = {
    "json": ("export_chatgpt_json", None),
    "csv": ("export_chatgpt_csv", None),
    "sub2api": ("export_chatgpt_sub2api", None),
    "cpa": ("export_chatgpt_cpa", None),
    "kiro-go": ("export_kiro_go", "kiro"),
    "any2api": ("export_any2api", None),
    "grok-sso": ("export_grok_sso", "grok"),
    "grok-cpa": ("export_grok_cpa", "grok"),
    "grok": ("export_grok", "grok"),
    "chatgpt": ("export_chatgpt", "chatgpt"),
    "kiro": ("export_kiro", "kiro"),
    "cursor": ("export_cursor", "cursor"),
    "windsurf": ("export_windsurf", "windsurf"),
    "anything": ("export_anything", "anything"),
    "blink": ("export_blink", "blink"),
    "cerebras": ("export_cerebras", "cerebras"),
    "openblocklabs": ("export_openblocklabs", "openblocklabs"),
    "tavily": ("export_tavily", "tavily"),
    "trae": ("export_trae", "trae"),
}
_PLATFORM_IMPORTS = {
    "chatgpt", "kiro", "cursor", "windsurf", "anything", "blink", "cerebras",
    "openblocklabs", "tavily", "trae", "grok",
}
_BAD_REQUEST = {400: {"model": ErrorDetail}}
_NOT_FOUND = {404: {"model": ErrorDetail}}


class AccountCreateRequest(BaseModel):
    platform: str = Field(description="平台标识（如 chatgpt、grok、kiro、windsurf 等）")
    email: str = Field(description="账号邮箱")
    password: str = Field(description="账号密码")
    account_type: str = Field(default="account_only", description="账号类型（如 account_only、oauth 等）")
    extra: dict = Field(default_factory=dict, description="平台扩展字段 JSON")
    state: dict | None = Field(default=None, description="账号状态快照")
    subscription: dict | None = Field(default=None, description="订阅信息快照")
    credentials: dict | None = Field(default=None, description="平台凭据数据")
    oauth: dict | None = Field(default=None, description="OAuth 令牌数据")
    provider_resources: list[dict] = Field(default_factory=list, description="关联的外部 Provider 资源列表")


class AccountUpdateRequest(BaseModel):
    password: Optional[str] = Field(default=None, description="新密码")
    account_type: Optional[str] = Field(default=None, description="账号类型")
    extra: Optional[dict] = Field(default=None, description="平台扩展字段 JSON")
    state: Optional[dict] = Field(default=None, description="账号状态快照")
    subscription: Optional[dict] = Field(default=None, description="订阅信息快照")
    credentials: Optional[dict] = Field(default=None, description="平台凭据数据")
    oauth: Optional[dict] = Field(default=None, description="OAuth 令牌数据")
    provider_resources: Optional[list[dict]] = Field(default=None, description="关联的外部 Provider 资源列表")


class ImportRequest(BaseModel):
    platform: str = Field(min_length=1, pattern=r"\S", description="目标平台标识")
    lines: list[str] | None = Field(default=None, description="按行传入的通用导入列表（与 text 二选一）")
    text: str | None = Field(default=None, description="平台原始导入文本内容（与 lines 二选一）")

    @model_validator(mode="after")
    def require_one_source(self) -> ImportRequest:
        if (self.lines is None) == (self.text is None):
            raise ValueError("Provide either lines or text")
        return self


class BatchExportRequest(BaseModel):
    format: str = Field(json_schema_extra={"enum": list(_EXPORT_FORMATS)}, description="导出格式（如 json、csv、sub2api、cpa、kiro-go、any2api、grok-sso、grok-cpa 或具体平台名）")
    platform: str = Field(default="chatgpt", description="目标平台标识")
    ids: list[int] = Field(default_factory=list, description="指定导出的账号 ID 列表")
    select_all: bool = Field(default=False, description="为 true 时按当前筛选条件导出全部匹配账号")
    account_type: Optional[str] = Field(default=None, description="按账号类型筛选")
    account_status: Optional[str] = Field(default=None, description="按账号状态筛选")
    subscription_status: Optional[str] = Field(default=None, description="按订阅状态筛选")
    subscription_plan: Optional[str] = Field(default=None, description="按订阅套餐筛选")
    credential_status: Optional[str] = Field(default=None, description="按凭据状态筛选")
    oauth_status: Optional[str] = Field(default=None, description="按 OAuth 状态筛选")
    search_filter: Optional[str] = Field(default=None, description="邮箱关键字模糊筛选")


class AccountDeleteRequest(BaseModel):
    platform: str = Field(description="目标平台标识")
    ids: list[PositiveInt] = Field(description="待删除的账号 ID 列表")


class AccountStateResponse(BaseModel):
    account_status: str = Field(description="账号有效性状态")
    actual_email: str = Field(description="检测返回的实际邮箱")
    checked_at: datetime | None = Field(description="最近检测时间")
    check_error: str = Field(description="最近检测错误信息")
    updated_at: datetime = Field(description="更新时间")


class AccountSubscriptionResponse(BaseModel):
    subscription_status: str = Field(description="订阅状态")
    subscription_plan: str = Field(description="订阅套餐名称")
    expires_at: datetime | None = Field(description="订阅到期时间")
    usage: dict[str, Any] = Field(description="用量明细")
    updated_at: datetime = Field(description="更新时间")


class AccountCredentialsResponse(BaseModel):
    data: dict[str, Any] = Field(description="凭据详情对象")
    status: str | None = Field(description="凭据状态")
    checked_at: datetime | None = Field(description="最近校验时间")
    check_error: str = Field(description="最近校验错误信息")
    updated_at: datetime = Field(description="更新时间")


class AccountOAuthResponse(BaseModel):
    access_token: str = Field(description="访问令牌")
    refresh_token: str = Field(description="刷新令牌")
    expires_at: datetime | None = Field(description="令牌过期时间")
    last_refresh_at: datetime | None = Field(description="最近刷新时间")
    extra: dict[str, Any] = Field(description="OAuth 扩展字段")
    status: str | None = Field(description="OAuth 状态")
    checked_at: datetime | None = Field(description="最近校验时间")
    check_error: str = Field(description="最近校验错误")


class AccountProviderResourceResponse(BaseModel):
    id: int = Field(description="资源记录 ID")
    provider_type: str = Field(description="Provider 服务域类型")
    provider_key: str = Field(description="Provider 标识键")
    resource_id: str = Field(description="上游资源 ID")
    resource_value: str = Field(description="资源值（如邮箱地址或手机号）")
    credentials: dict[str, Any] = Field(description="资源关联凭据")


class AccountResponse(BaseModel):
    id: int = Field(description="账号 ID")
    platform: str = Field(description="所属平台")
    email: str = Field(description="账号邮箱")
    password: str = Field(description="账号密码")
    account_type: str = Field(description="账号类型")
    extra: dict[str, Any] = Field(description="平台扩展数据")
    state: AccountStateResponse | None = Field(description="账号状态信息")
    subscription: AccountSubscriptionResponse | None = Field(description="订阅信息")
    credentials: AccountCredentialsResponse | None = Field(description="凭据信息")
    oauth: AccountOAuthResponse | None = Field(description="OAuth 信息")
    provider_resources: list[AccountProviderResourceResponse] = Field(description="关联的 Provider 资源列表")
    display_summary: dict[str, Any] = Field(description="前端展示用摘要字段")
    created_at: datetime | None = Field(description="创建时间")


class AccountListResponse(BaseModel):
    total: int = Field(description="符合条件的账号总数")
    page: int = Field(description="当前页码")
    items: list[AccountResponse] = Field(description="当前页账号列表")


class AccountStatsResponse(BaseModel):
    total: int = Field(description="账号总数")
    by_platform: dict[str, int] = Field(description="按平台统计数量")
    by_account_type: dict[str, int] = Field(description="按账号类型统计数量")
    by_account_status: dict[str, int] = Field(description="按账号状态统计数量")
    by_subscription_status: dict[str, int] = Field(description="按订阅状态统计数量")
    by_subscription_plan: dict[str, int] = Field(description="按订阅套餐统计数量")
    by_credential_status: dict[str, int] = Field(description="按凭据状态统计数量")
    by_oauth_status: dict[str, int] = Field(description="按 OAuth 状态统计数量")


class AccountImportResponse(BaseModel):
    created: int = Field(description="成功导入并创建的账号数")
    platform: str | None = Field(default=None, description="目标平台")
    skipped: int = Field(default=0, description="跳过的重复或无效记录数")
    status: Literal["ok", "partial", "not_implemented"] = Field(default="ok", description="导入结果状态")
    message: str | None = Field(default=None, description="结果说明信息")
    received_lines: int = Field(default=0, description="接收到的文本行数")
    received_items: int = Field(default=0, description="解析出的条目数")
    errors: list[str] = Field(default_factory=list, description="导入过程中的错误详情列表")


class AccountDeleteResponse(DeletedCountResponse):
    requested: int = Field(description="请求删除的账号总数")


def _stream_artifact(artifact: ExportArtifact) -> StreamingResponse:
    body = artifact.content if isinstance(artifact.content, io.BytesIO) else iter([artifact.content])
    return StreamingResponse(
        body,
        media_type=artifact.media_type,
        headers={"Content-Disposition": f"attachment; filename={artifact.filename}"},
    )


def _download_response(*media_types: str) -> dict:
    return {
        "description": "账号导出文件流附件",
        "headers": {"Content-Disposition": {"description": "下载文件名响应头", "schema": {"type": "string"}}},
        "content": {media_type: {"schema": {"type": "string", "format": "binary"}} for media_type in media_types},
    }


@router.get("", response_model=AccountListResponse, summary="分页查询账号列表")
def list_accounts(
    platform: str = "", account_type: str = "", account_status: str = "",
    subscription_status: str = "", subscription_plan: str = "",
    credential_status: str = "", oauth_status: str = "", email: str = "",
    created_after: str = "", created_before: str = "", sort_by: str = "created_at",
    sort_order: str = "desc", page: int = 1, page_size: int = 30,
):
    return service.list_accounts(AccountQuery(
        platform=platform, account_type=account_type, account_status=account_status,
        subscription_status=subscription_status, subscription_plan=subscription_plan,
        credential_status=credential_status, oauth_status=oauth_status, email=email,
        created_after=created_after, created_before=created_before, sort_by=sort_by,
        sort_order=sort_order, page=page, page_size=page_size,
    ))


@router.post(
    "", status_code=201, response_model=AccountResponse, summary="新建账号记录", responses=_BAD_REQUEST,
)
def create_account(body: AccountCreateRequest):
    try:
        return service.create_account(AccountCreateCommand(**body.model_dump()))
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


@router.get("/stats", response_model=AccountStatsResponse, summary="获取账号多维度统计")
def get_stats():
    return service.get_stats()


@router.get(
    "/exports", response_class=StreamingResponse, summary="导出账号 CSV 文件",
    responses={200: _download_response("text/csv")},
)
def export_accounts(
    platform: str = "",
    account_status: str = "",
    subscription_status: str = "",
    subscription_plan: str = "",
):
    content = service.export_csv(AccountQuery(
        platform=platform,
        account_status=account_status,
        subscription_status=subscription_status,
        subscription_plan=subscription_plan,
        page=1,
        page_size=100000,
    ))
    return StreamingResponse(
        iter([content]),
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=accounts.csv"},
    )


@router.post(
    "/exports", response_class=StreamingResponse, summary="按指定格式批量导出账号",
    responses={200: _download_response("application/json", "text/csv", "text/plain", "application/zip"), **_BAD_REQUEST},
)
def export_selected_accounts(body: BatchExportRequest):
    exporter = _EXPORT_FORMATS.get(body.format)
    if exporter is None:
        raise HTTPException(400, f"Unknown export format: {body.format}")
    method, platform = exporter
    selection = AccountExportSelection(
        platform=platform if platform is not None else body.platform,
        ids=body.ids,
        select_all=body.select_all,
        account_type=body.account_type or "",
        account_status=body.account_status or "",
        subscription_status=body.subscription_status or "",
        subscription_plan=body.subscription_plan or "",
        credential_status=body.credential_status or "",
        oauth_status=body.oauth_status or "",
        email=body.search_filter or "",
    )
    try:
        artifact = getattr(exports_service, method)(selection)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    return _stream_artifact(artifact)


@router.post(
    "/imports", response_model=AccountImportResponse, response_model_exclude_unset=True,
    summary="批量导入账号",
)
def import_accounts(body: ImportRequest):
    if body.text is None:
        return service.import_accounts(body.platform, body.lines or [])
    if body.platform in _PLATFORM_IMPORTS:
        return getattr(imports_service, f"import_{body.platform}")(body.text)
    return service.import_accounts(body.platform, body.text.splitlines())


@router.delete("", response_model=AccountDeleteResponse, summary="批量删除账号", responses=_BAD_REQUEST)
def delete_accounts(body: AccountDeleteRequest):
    try:
        return service.delete_accounts(AccountDeleteCommand(platform=body.platform, ids=body.ids))
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


def _require_account(account_id: int) -> dict:
    item = service.get_account(account_id)
    if not item:
        raise HTTPException(404, "账号不存在")
    return item


@router.get(
    "/{account_id:int}", response_model=AccountResponse, summary="获取单个账号详情", responses=_NOT_FOUND,
)
def get_account(account_id: int):
    return _require_account(account_id)


@router.patch(
    "/{account_id:int}", response_model=AccountResponse, summary="更新单个账号信息", responses=_NOT_FOUND,
)
def update_account(account_id: int, body: AccountUpdateRequest):
    item = service.update_account(account_id, AccountUpdateCommand(**body.model_dump()))
    if not item:
        raise HTTPException(404, "账号不存在")
    return item


@router.delete(
    "/{account_id:int}", response_model=AccountDeleteResponse, summary="删除单个账号", responses=_NOT_FOUND,
)
def delete_account(account_id: int):
    item = _require_account(account_id)
    result = service.delete_accounts(AccountDeleteCommand(platform=item["platform"], ids=[account_id]))
    if not result["deleted"]:
        raise HTTPException(404, "账号不存在")
    return result
