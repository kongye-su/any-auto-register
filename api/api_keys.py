from datetime import datetime
from typing import Literal

from fastapi import APIRouter, HTTPException, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.routing import APIRoute
from pydantic import BaseModel, ConfigDict, StrictBool, StrictInt, field_validator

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


@router.get("/api-keys")
def list_keys(
    response: Response, search: str | None = None,
    status: Literal["active", "disabled", "expired"] | None = None, scope: str | None = None,
):
    response.headers["Cache-Control"] = "no-store"
    return api_keys.list_keys(search=search, status=status, scope=scope)


@router.post("/api-keys")
def create_key(body: KeyCreate, response: Response):
    try:
        item = api_keys.create_key(**body.model_dump(exclude_unset=True))
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    response.headers["Cache-Control"] = "no-store"
    return item


@router.patch("/api-keys/{key_id}")
def update_key(key_id: int, body: KeyPatch, response: Response):
    try:
        item = api_keys.update_key(key_id, **body.model_dump(exclude_unset=True))
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    if item is None:
        raise HTTPException(404, "API key not found")
    response.headers["Cache-Control"] = "no-store"
    return item


@router.delete("/api-keys/{key_id}")
def delete_key(key_id: int):
    if not api_keys.delete_key(key_id):
        raise HTTPException(404, "API key not found")
    return {"ok": True}


@router.get("/provider-api/stats")
def get_stats(days: int | None = None, api_key_id: int | None = None):
    try:
        return provider_api_logs.get_stats(days=days, api_key_id=api_key_id)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


@router.get("/provider-api/logs")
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


@router.delete("/provider-api/logs")
def prune_logs(before_days: int):
    try:
        return provider_api_logs.prune_logs(before_days)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


@router.get("/provider-api/sessions")
def list_sessions(
    provider_type: str | None = None, status: str | None = None, api_key_id: int | None = None,
    page: int = Query(1, ge=1), page_size: int = Query(50, ge=1),
):
    return provider_api_logs.list_sessions(
        provider_type=provider_type, status=status, api_key_id=api_key_id, page=page, page_size=page_size,
    )
