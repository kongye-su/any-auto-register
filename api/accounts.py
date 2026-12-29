from __future__ import annotations

import io
from typing import Optional

from fastapi import APIRouter, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from application.account_exports import AccountExportsService, ExportArtifact
from application.account_imports import AccountImportService
from application.accounts import AccountsService
from domain.accounts import AccountCreateCommand, AccountDeleteCommand, AccountExportSelection, AccountQuery, AccountUpdateCommand

router = APIRouter(prefix="/accounts", tags=["accounts"])
service = AccountsService()
exports_service = AccountExportsService()
imports_service = AccountImportService()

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
    platform: Optional[str] = None
    lines: list[str] = Field(default_factory=list)


class PlatformImportRequest(BaseModel):
    text: str = ""


class BatchExportRequest(BaseModel):
    platform: str = "chatgpt"
    ids: list[int] = Field(default_factory=list)
    select_all: bool = False
    account_type: Optional[str] = None
    account_status: Optional[str] = None
    subscription_status: Optional[str] = None
    subscription_plan: Optional[str] = None
    credential_status: Optional[str] = None
    oauth_status: Optional[str] = None
    email_service_filter: Optional[str] = None
    search_filter: Optional[str] = None


class AccountDeleteRequest(BaseModel):
    platform: str
    ids: list[int] = Field(default_factory=list)


def _stream_artifact(artifact: ExportArtifact) -> StreamingResponse:
    if isinstance(artifact.content, io.BytesIO):
        body = artifact.content
    elif isinstance(artifact.content, bytes):
        body = iter([artifact.content])
    else:
        body = iter([artifact.content])
    return StreamingResponse(
        body,
        media_type=artifact.media_type,
        headers={"Content-Disposition": f"attachment; filename={artifact.filename}"},
    )


@router.get("")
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


@router.post("")
def create_account(body: AccountCreateRequest):
    try:
        return service.create_account(AccountCreateCommand(**body.model_dump()))
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


@router.get("/stats")
def get_stats():
    return service.get_stats()


@router.get("/export")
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


@router.post("/export/json")
def export_accounts_json(body: BatchExportRequest):
    try:
        artifact = exports_service.export_chatgpt_json(
            AccountExportSelection(
                platform=body.platform,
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
        )
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    return _stream_artifact(artifact)


@router.post("/export/csv")
def export_accounts_csv(body: BatchExportRequest):
    try:
        artifact = exports_service.export_chatgpt_csv(
            AccountExportSelection(
                platform=body.platform,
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
        )
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    return _stream_artifact(artifact)


@router.post("/export/sub2api")
def export_accounts_sub2api(body: BatchExportRequest):
    try:
        artifact = exports_service.export_chatgpt_sub2api(
            AccountExportSelection(
                platform=body.platform,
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
        )
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    return _stream_artifact(artifact)


@router.post("/export/cpa")
def export_accounts_cpa(body: BatchExportRequest):
    try:
        artifact = exports_service.export_chatgpt_cpa(
            AccountExportSelection(
                platform=body.platform,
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
        )
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    return _stream_artifact(artifact)


@router.post("/export/kiro-go")
def export_accounts_kiro_go(body: BatchExportRequest):
    try:
        artifact = exports_service.export_kiro_go(
            AccountExportSelection(
                platform="kiro",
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
        )
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    return _stream_artifact(artifact)


@router.post("/export/any2api")
def export_accounts_any2api(body: BatchExportRequest):
    try:
        artifact = exports_service.export_any2api(
            AccountExportSelection(
                platform=body.platform,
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
        )
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    return _stream_artifact(artifact)


@router.post("/export/grok-sso")
def export_accounts_grok_sso(body: BatchExportRequest):
    try:
        artifact = exports_service.export_grok_sso(
            AccountExportSelection(
                platform="grok",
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
        )
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    return _stream_artifact(artifact)


@router.post("/export/grok-cpa")
def export_accounts_grok_cpa(body: BatchExportRequest):
    try:
        artifact = exports_service.export_grok_cpa(
            AccountExportSelection(
                platform="grok",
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
        )
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    return _stream_artifact(artifact)


@router.post("/export/grok")
def export_accounts_grok(body: BatchExportRequest):
    try:
        artifact = exports_service.export_grok(
            AccountExportSelection(
                platform="grok",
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
        )
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    return _stream_artifact(artifact)


@router.post("/export/chatgpt")
def export_accounts_chatgpt(body: BatchExportRequest):
    try:
        artifact = exports_service.export_chatgpt(
            AccountExportSelection(
                platform="chatgpt",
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
        )
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    return _stream_artifact(artifact)


@router.post("/export/kiro")
def export_accounts_kiro(body: BatchExportRequest):
    try:
        artifact = exports_service.export_kiro(
            AccountExportSelection(
                platform="kiro",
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
        )
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    return _stream_artifact(artifact)


@router.post("/export/cursor")
def export_accounts_cursor(body: BatchExportRequest):
    try:
        artifact = exports_service.export_cursor(
            AccountExportSelection(
                platform="cursor",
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
        )
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    return _stream_artifact(artifact)


@router.post("/export/windsurf")
def export_accounts_windsurf(body: BatchExportRequest):
    try:
        artifact = exports_service.export_windsurf(
            AccountExportSelection(
                platform="windsurf",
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
        )
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    return _stream_artifact(artifact)


@router.post("/export/anything")
def export_accounts_anything(body: BatchExportRequest):
    try:
        artifact = exports_service.export_anything(
            AccountExportSelection(
                platform="anything",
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
        )
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    return _stream_artifact(artifact)


@router.post("/export/blink")
def export_accounts_blink(body: BatchExportRequest):
    try:
        artifact = exports_service.export_blink(
            AccountExportSelection(
                platform="blink",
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
        )
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    return _stream_artifact(artifact)


@router.post("/export/cerebras")
def export_accounts_cerebras(body: BatchExportRequest):
    try:
        artifact = exports_service.export_cerebras(
            AccountExportSelection(
                platform="cerebras",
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
        )
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    return _stream_artifact(artifact)


@router.post("/export/openblocklabs")
def export_accounts_openblocklabs(body: BatchExportRequest):
    try:
        artifact = exports_service.export_openblocklabs(
            AccountExportSelection(
                platform="openblocklabs",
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
        )
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    return _stream_artifact(artifact)


@router.post("/export/tavily")
def export_accounts_tavily(body: BatchExportRequest):
    try:
        artifact = exports_service.export_tavily(
            AccountExportSelection(
                platform="tavily",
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
        )
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    return _stream_artifact(artifact)


@router.post("/export/trae")
def export_accounts_trae(body: BatchExportRequest):
    try:
        artifact = exports_service.export_trae(
            AccountExportSelection(
                platform="trae",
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
        )
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    return _stream_artifact(artifact)


@router.post("/import")
def import_accounts(body: ImportRequest):
    return service.import_accounts(body.platform, body.lines)


@router.post("/import/chatgpt")
def import_accounts_chatgpt(body: PlatformImportRequest):
    return imports_service.import_chatgpt(body.text)


@router.post("/import/kiro")
def import_accounts_kiro(body: PlatformImportRequest):
    return imports_service.import_kiro(body.text)


@router.post("/import/cursor")
def import_accounts_cursor(body: PlatformImportRequest):
    return imports_service.import_cursor(body.text)


@router.post("/import/windsurf")
def import_accounts_windsurf(body: PlatformImportRequest):
    return imports_service.import_windsurf(body.text)


@router.post("/import/anything")
def import_accounts_anything(body: PlatformImportRequest):
    return imports_service.import_anything(body.text)


@router.post("/import/blink")
def import_accounts_blink(body: PlatformImportRequest):
    return imports_service.import_blink(body.text)


@router.post("/import/cerebras")
def import_accounts_cerebras(body: PlatformImportRequest):
    return imports_service.import_cerebras(body.text)


@router.post("/import/openblocklabs")
def import_accounts_openblocklabs(body: PlatformImportRequest):
    return imports_service.import_openblocklabs(body.text)


@router.post("/import/tavily")
def import_accounts_tavily(body: PlatformImportRequest):
    return imports_service.import_tavily(body.text)


@router.post("/import/trae")
def import_accounts_trae(body: PlatformImportRequest):
    return imports_service.import_trae(body.text)


@router.post("/import/grok")
def import_accounts_grok(body: PlatformImportRequest):
    return imports_service.import_grok(body.text)


@router.post("/delete")
def delete_accounts(body: AccountDeleteRequest):
    try:
        return service.delete_accounts(AccountDeleteCommand(platform=body.platform, ids=body.ids))
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


@router.get("/{account_id}")
def get_account(account_id: int):
    item = service.get_account(account_id)
    if not item:
        raise HTTPException(404, "账号不存在")
    return item


@router.patch("/{account_id}")
def update_account(account_id: int, body: AccountUpdateRequest):
    payload = body.model_dump()
    payload["state"] = payload.get("state")
    item = service.update_account(account_id, AccountUpdateCommand(**payload))
    if not item:
        raise HTTPException(404, "账号不存在")
    return item


