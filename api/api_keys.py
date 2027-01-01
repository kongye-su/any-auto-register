from datetime import datetime
from typing import Literal

from fastapi import APIRouter, HTTPException, Query, Request, Response, status
from fastapi.exceptions import RequestValidationError
from fastapi.routing import APIRoute
from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt, field_validator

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

    name: str | None = Field(default=None, description="API Key 名称")
    scopes: list[str] | None = Field(default=None, description="授权 Scope 列表（如 mailbox/sms/captcha/proxy/vision 或 *）")
    ip_whitelist: list[str] | None = Field(default=None, description="允许访问的客户端 IP / CIDR 白名单（空列表表示不限制）")
    enabled: StrictBool | None = Field(default=None, description="是否启用该密钥")
    expires_at: datetime | None = Field(default=None, description="绝对过期时间（ISO 8601，与 expires_in_days 二选一）")
    expires_in_days: StrictInt | None = Field(default=None, description="有效天数（从当前时间起算，与 expires_at 二选一）")

    @field_validator("expires_at", mode="before")
    @classmethod
    def parse_expiry(cls, value):
        if value is None or isinstance(value, datetime):
            return value
        if not isinstance(value, str):
            raise ValueError("expires_at must be an ISO 8601 datetime")
        return datetime.fromisoformat(value)


class KeyCreate(KeyPatch):
    name: str = Field(description="API Key 名称")
    scopes: list[str] = Field(description="授权 Scope 列表（至少 1 项，如 mailbox/sms/captcha/proxy/vision 或 *）")


class ApiKeyItem(BaseModel):
    id: int = Field(description="密钥记录 ID")
    name: str = Field(description="密钥名称")
    api_key: str = Field(description="完整密钥值")
    key_preview: str = Field(description="脱敏展示的密钥预览")
    scopes: list[str] = Field(description="已授权 Scope 列表")
    ip_whitelist: list[str] = Field(description="客户端 IP 白名单")
    enabled: bool = Field(description="是否启用")
    expires_at: datetime | None = Field(description="过期时间（null 表示永不过期）")
    last_used_at: datetime | None = Field(description="最近调用时间")
    created_at: datetime = Field(description="创建时间")
    updated_at: datetime = Field(description="更新时间")
    today_calls: int = Field(description="今日调用次数")
    total_calls: int = Field(description="累计调用次数")


class ProviderStats(BaseModel):
    total_calls: int = Field(description="总调用次数")
    success_calls: int = Field(description="2xx 成功调用次数")
    success_rate: float = Field(description="调用成功率（百分比）")
    avg_latency_ms: int = Field(description="平均响应耗时（毫秒）")
    active_sessions: int = Field(description="当前活跃服务会话数")


class ApiKeyList(BaseModel):
    items: list[ApiKeyItem] = Field(description="API Key 列表")
    total: int = Field(description="总密钥数")


class ProviderLog(BaseModel):
    id: int = Field(description="审计日志 ID")
    request_id: str = Field(description="请求追踪 ID（X-Request-Id）")
    api_key_id: int | None = Field(description="关联的 API Key ID")
    api_key_name: str | None = Field(description="关联的 API Key 名称")
    session_id: str | None = Field(description="关联的服务会话 ID")
    method: str = Field(description="HTTP 方法")
    path: str = Field(description="请求路径")
    provider_type: str = Field(description="服务域类型")
    provider_key: str = Field(description="实际使用的 Provider 标识")
    action: str = Field(description="业务动作标识")
    status_code: int = Field(description="HTTP 响应状态码")
    latency_ms: int = Field(description="请求耗时（毫秒）")
    client_ip: str = Field(description="调用方客户端 IP")
    error: str = Field(description="错误码（成功时为空）")
    request_summary: dict = Field(description="脱敏后的请求摘要")
    response_summary: dict = Field(description="脱敏后的响应摘要")
    created_at: datetime = Field(description="调用时间")


class ProviderSession(BaseModel):
    id: str = Field(description="会话句柄 ID（如 mbx_... / sms_...）")
    api_key_id: int | None = Field(description="归属 API Key ID（工作台创建为 null）")
    api_key_name: str | None = Field(description="归属 API Key 名称")
    provider_type: str = Field(description="服务域类型（mailbox/sms）")
    provider_key: str = Field(description="Provider 标识")
    external_id: str = Field(description="上游外部资源 ID")
    resource_value: str = Field(description="资源值（邮箱地址或手机号）")
    status: str = Field(description="会话状态（active/completed/cancelled/expired）")
    result: dict = Field(description="已获取到的验证码/链接等结果摘要")
    expires_at: datetime = Field(description="过期时间")
    closed_at: datetime | None = Field(description="关闭时间")
    created_at: datetime = Field(description="创建时间")


@router.get("/api-keys", response_model=ApiKeyList, summary="查询外部服务 API Key 列表", tags=["api-keys"])
def list_keys(
    response: Response, search: str | None = None,
    status: Literal["active", "disabled", "expired"] | None = None, scope: str | None = None,
):
    response.headers["Cache-Control"] = "no-store"
    return api_keys.list_keys(search=search, status=status, scope=scope)


@router.post("/api-keys", response_model=ApiKeyItem, status_code=status.HTTP_201_CREATED, summary="创建外部服务 API Key", tags=["api-keys"])
def create_key(body: KeyCreate, response: Response):
    try:
        item = api_keys.create_key(**body.model_dump(exclude_unset=True))
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    response.headers["Cache-Control"] = "no-store"
    return item


@router.patch("/api-keys/{key_id}", response_model=ApiKeyItem, summary="更新外部服务 API Key", tags=["api-keys"])
def update_key(key_id: int, body: KeyPatch, response: Response):
    try:
        item = api_keys.update_key(key_id, **body.model_dump(exclude_unset=True))
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    if item is None:
        raise HTTPException(404, "API key not found")
    response.headers["Cache-Control"] = "no-store"
    return item


@router.delete("/api-keys/{key_id}", response_model=OkResponse, summary="删除外部服务 API Key", tags=["api-keys"])
def delete_key(key_id: int):
    if not api_keys.delete_key(key_id):
        raise HTTPException(404, "API key not found")
    return {"ok": True}


@router.get("/provider-api/stats", response_model=ProviderStats, summary="获取对外 /v1 服务调用统计", tags=["provider-api-audit"])
def get_stats(days: int | None = None, api_key_id: int | None = None):
    try:
        return provider_api_logs.get_stats(days=days, api_key_id=api_key_id)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


@router.get("/provider-api/logs", response_model=PaginatedResponse[ProviderLog], summary="分页查询对外 /v1 调用审计日志", tags=["provider-api-audit"])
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


@router.delete("/provider-api/logs", response_model=DeletedCountResponse, summary="清理历史 /v1 调用审计日志", tags=["provider-api-audit"])
def prune_logs(before_days: int):
    try:
        return provider_api_logs.prune_logs(before_days)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


@router.get("/provider-api/sessions", response_model=PaginatedResponse[ProviderSession], summary="分页查询 Provider 服务会话列表", tags=["provider-api-audit"])
def list_sessions(
    provider_type: str | None = None, status: str | None = None, api_key_id: int | None = None,
    page: int = Query(1, ge=1), page_size: int = Query(50, ge=1),
):
    return provider_api_logs.list_sessions(
        provider_type=provider_type, status=status, api_key_id=api_key_id, page=page, page_size=page_size,
    )
