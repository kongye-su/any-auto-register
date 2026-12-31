from datetime import datetime
from typing import Literal

from fastapi import APIRouter, HTTPException, Query, Request, Response, status
from fastapi.exceptions import RequestValidationError
from fastapi.routing import APIRoute
from pydantic import BaseModel, ConfigDict, StrictBool, StrictInt, field_validator

from api.schemas import DeletedCountResponse, OkResponse, PaginatedResponse

from app.providers import api_keys, provider_api_logs


class _AdminRoute(APIRoute):
    def get_route_handler(self):
        handler = super().get_route_handler()

        async def validated(request: Request):
            try:
                return await handler(request)
            except RequestValidationError:
                raise HTTPException(400, "Invalid request parameters") from None

        return validated


router = APIRouter(tags=["provider-api-admin"], route_class=_AdminRoute)


class KeyPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = None
    scopes: list[str] | None = None
    ip_whitelist: list[str] | None = None
    enabled: StrictBool | None = None
    expires_at: datetime | None = None
    expires_in_days: StrictInt | None = None

    @field_validator("expires_at", mode="before")
    @classmethod
    def parse_expiry(cls, value):
        if value is None or isinstance(value, datetime):
            return value
        if not isinstance(value, str):
            raise ValueError("expires_at must be an ISO 8601 datetime")
        return datetime.fromisoformat(value)


class KeyCreate(KeyPatch):
    name: str
    scopes: list[str]


class ApiKeyItem(BaseModel):
    id: int
    name: str
    api_key: str
    key_preview: str
    scopes: list[str]
    ip_whitelist: list[str]
    enabled: bool
    expires_at: datetime | None
    last_used_at: datetime | None
    created_at: datetime
    updated_at: datetime
    today_calls: int
    total_calls: int


class ProviderStats(BaseModel):
    total_calls: int
    success_calls: int
    success_rate: float
    avg_latency_ms: int
    active_sessions: int


class ApiKeyList(BaseModel):
    items: list[ApiKeyItem]
    total: int


class ProviderLog(BaseModel):
    id: int
    request_id: str
    api_key_id: int | None
    api_key_name: str | None
    session_id: str | None
    method: str
    path: str
    provider_type: str
    provider_key: str
    action: str
    status_code: int
    latency_ms: int
    client_ip: str
    error: str
    request_summary: dict
    response_summary: dict
    created_at: datetime


class ProviderSession(BaseModel):
    id: str
    api_key_id: int | None
    api_key_name: str | None
    provider_type: str
    provider_key: str
    external_id: str
    resource_value: str
    status: str
    result: dict
    expires_at: datetime
    closed_at: datetime | None
    created_at: datetime


@router.get("/api-keys", response_model=ApiKeyList, summary="List API keys", tags=["api-keys"])
def list_keys(
    response: Response, search: str | None = None,
    status: Literal["active", "disabled", "expired"] | None = None, scope: str | None = None,
):
    response.headers["Cache-Control"] = "no-store"
    return api_keys.list_keys(search=search, status=status, scope=scope)


@router.post("/api-keys", response_model=ApiKeyItem, status_code=status.HTTP_201_CREATED, summary="Create an API key", tags=["api-keys"])
def create_key(body: KeyCreate, response: Response):
    try:
        item = api_keys.create_key(**body.model_dump(exclude_unset=True))
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    response.headers["Cache-Control"] = "no-store"
    return item


@router.patch("/api-keys/{key_id}", response_model=ApiKeyItem, summary="Update an API key", tags=["api-keys"])
def update_key(key_id: int, body: KeyPatch, response: Response):
    try:
        item = api_keys.update_key(key_id, **body.model_dump(exclude_unset=True))
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    if item is None:
        raise HTTPException(404, "API key not found")
    response.headers["Cache-Control"] = "no-store"
    return item


@router.delete("/api-keys/{key_id}", response_model=OkResponse, summary="Delete an API key", tags=["api-keys"])
def delete_key(key_id: int):
    if not api_keys.delete_key(key_id):
        raise HTTPException(404, "API key not found")
    return {"ok": True}


@router.get("/provider-api/stats", response_model=ProviderStats, summary="Get provider API statistics", tags=["provider-api-audit"])
def get_stats(days: int | None = None, api_key_id: int | None = None):
    try:
        return provider_api_logs.get_stats(days=days, api_key_id=api_key_id)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


@router.get("/provider-api/logs", response_model=PaginatedResponse[ProviderLog], summary="List provider API logs", tags=["provider-api-audit"])
def list_logs(
    api_key_id: int | None = None, provider_type: str | None = None,
    status_group: Literal["2xx", "4xx", "5xx"] | None = None, status_code: int | None = None,
    request_id: str | None = None, session_id: str | None = None, days: int | None = None,
    page: int = Query(1, ge=1), page_size: int = Query(50, ge=1),
):
    try:
        return provider_api_logs.list_logs(
            api_key_id=api_key_id, provider_type=provider_type, status_group=status_group,
            status_code=status_code, request_id=request_id, session_id=session_id, days=days,
            page=page, page_size=page_size,
        )
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


@router.delete("/provider-api/logs", response_model=DeletedCountResponse, summary="Delete old provider API logs", tags=["provider-api-audit"])
def prune_logs(before_days: int):
    try:
        return provider_api_logs.prune_logs(before_days)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


@router.get("/provider-api/sessions", response_model=PaginatedResponse[ProviderSession], summary="List provider sessions", tags=["provider-api-audit"])
def list_sessions(
    provider_type: str | None = None, status: str | None = None, api_key_id: int | None = None,
    page: int = Query(1, ge=1), page_size: int = Query(50, ge=1),
):
    return provider_api_logs.list_sessions(
        provider_type=provider_type, status=status, api_key_id=api_key_id, page=page, page_size=page_size,
    )
