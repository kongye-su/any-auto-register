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
    platform: str
    email: str
    password: str
    account_type: str = "account_only"
    extra: dict = Field(default_factory=dict)
    state: dict | None = None
    subscription: dict | None = None
    credentials: dict | None = None
    oauth: dict | None = None
    provider_resources: list[dict] = Field(default_factory=list)


class AccountUpdateRequest(BaseModel):
    password: Optional[str] = None
    account_type: Optional[str] = None
    extra: Optional[dict] = None
    state: Optional[dict] = None
    subscription: Optional[dict] = None
    credentials: Optional[dict] = None
    oauth: Optional[dict] = None
    provider_resources: Optional[list[dict]] = None


class ImportRequest(BaseModel):
    platform: str = Field(min_length=1, pattern=r"\S")
    lines: list[str] | None = None
    text: str | None = None

    @model_validator(mode="after")
    def require_one_source(self) -> ImportRequest:
        if (self.lines is None) == (self.text is None):
            raise ValueError("Provide either lines or text")
        return self


class BatchExportRequest(BaseModel):
    format: str = Field(json_schema_extra={"enum": list(_EXPORT_FORMATS)})
    platform: str = "chatgpt"
    ids: list[int] = Field(default_factory=list)
    select_all: bool = False
    account_type: Optional[str] = None
    account_status: Optional[str] = None
    subscription_status: Optional[str] = None
    subscription_plan: Optional[str] = None
    credential_status: Optional[str] = None
    oauth_status: Optional[str] = None
    search_filter: Optional[str] = None


class AccountDeleteRequest(BaseModel):
    platform: str
    ids: list[PositiveInt]


class AccountStateResponse(BaseModel):
    account_status: str
    actual_email: str
    checked_at: datetime | None
    check_error: str
    updated_at: datetime


class AccountSubscriptionResponse(BaseModel):
    subscription_status: str
    subscription_plan: str
    expires_at: datetime | None
    usage: dict[str, Any]
    updated_at: datetime


class AccountCredentialsResponse(BaseModel):
    data: dict[str, Any]
    status: str | None
    checked_at: datetime | None
    check_error: str
    updated_at: datetime


class AccountOAuthResponse(BaseModel):
    access_token: str
    refresh_token: str
    expires_at: datetime | None
    last_refresh_at: datetime | None
    extra: dict[str, Any]
    status: str | None
    checked_at: datetime | None
    check_error: str


class AccountProviderResourceResponse(BaseModel):
    id: int
    provider_type: str
    provider_key: str
    resource_id: str
    resource_value: str
    credentials: dict[str, Any]


class AccountResponse(BaseModel):
    id: int
    platform: str
    email: str
    password: str
    account_type: str
    extra: dict[str, Any]
    state: AccountStateResponse | None
    subscription: AccountSubscriptionResponse | None
    credentials: AccountCredentialsResponse | None
    oauth: AccountOAuthResponse | None
    provider_resources: list[AccountProviderResourceResponse]
    display_summary: dict[str, Any]
    created_at: datetime | None


class AccountListResponse(BaseModel):
    total: int
    page: int
    items: list[AccountResponse]


class AccountStatsResponse(BaseModel):
    total: int
    by_platform: dict[str, int]
    by_account_type: dict[str, int]
    by_account_status: dict[str, int]
    by_subscription_status: dict[str, int]
    by_subscription_plan: dict[str, int]
    by_credential_status: dict[str, int]
    by_oauth_status: dict[str, int]


class AccountImportResponse(BaseModel):
    created: int
    platform: str | None = None
    skipped: int = 0
    status: Literal["ok", "partial", "not_implemented"] = "ok"
    message: str | None = None
    received_lines: int = 0
    received_items: int = 0
    errors: list[str] = Field(default_factory=list)


class AccountDeleteResponse(DeletedCountResponse):
    requested: int


def _stream_artifact(artifact: ExportArtifact) -> StreamingResponse:
    body = artifact.content if isinstance(artifact.content, io.BytesIO) else iter([artifact.content])
    return StreamingResponse(
        body,
        media_type=artifact.media_type,
        headers={"Content-Disposition": f"attachment; filename={artifact.filename}"},
    )


def _download_response(*media_types: str) -> dict:
    return {
        "description": "Account export attachment",
        "headers": {"Content-Disposition": {"schema": {"type": "string"}}},
        "content": {media_type: {"schema": {"type": "string", "format": "binary"}} for media_type in media_types},
    }


@router.get("", response_model=AccountListResponse, summary="List accounts")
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
    "", status_code=201, response_model=AccountResponse, summary="Create an account", responses=_BAD_REQUEST,
)
def create_account(body: AccountCreateRequest):
    try:
        return service.create_account(AccountCreateCommand(**body.model_dump()))
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


@router.get("/stats", response_model=AccountStatsResponse, summary="Get account statistics")
def get_stats():
    return service.get_stats()


@router.get(
    "/exports", response_class=StreamingResponse, summary="Download an account CSV",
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
    "/exports", response_class=StreamingResponse, summary="Export accounts in a selected format",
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
    summary="Import accounts from lines or platform data",
)
def import_accounts(body: ImportRequest):
    if body.text is None:
        return service.import_accounts(body.platform, body.lines or [])
    if body.platform in _PLATFORM_IMPORTS:
        return getattr(imports_service, f"import_{body.platform}")(body.text)
    return service.import_accounts(body.platform, body.text.splitlines())


@router.delete("", response_model=AccountDeleteResponse, summary="Delete accounts", responses=_BAD_REQUEST)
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
    "/{account_id:int}", response_model=AccountResponse, summary="Get an account", responses=_NOT_FOUND,
)
def get_account(account_id: int):
    return _require_account(account_id)


@router.patch(
    "/{account_id:int}", response_model=AccountResponse, summary="Update an account", responses=_NOT_FOUND,
)
def update_account(account_id: int, body: AccountUpdateRequest):
    item = service.update_account(account_id, AccountUpdateCommand(**body.model_dump()))
    if not item:
        raise HTTPException(404, "账号不存在")
    return item


@router.delete(
    "/{account_id:int}", response_model=AccountDeleteResponse, summary="Delete an account", responses=_NOT_FOUND,
)
def delete_account(account_id: int):
    item = _require_account(account_id)
    result = service.delete_accounts(AccountDeleteCommand(platform=item["platform"], ids=[account_id]))
    if not result["deleted"]:
        raise HTTPException(404, "账号不存在")
    return result
