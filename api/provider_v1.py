from __future__ import annotations

import json
import logging
import secrets
from datetime import datetime
from time import perf_counter
from typing import Literal

from fastapi import APIRouter, Body, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, StrictBool, StrictInt
from starlette.datastructures import MutableHeaders
from starlette.exceptions import HTTPException
from starlette.requests import ClientDisconnect
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from api.schemas import OkResponse, V1ErrorResponse
from app.providers import api_keys, provider_api_logs, provider_service


def _errors(*statuses: int) -> dict:
    return {status: {"model": V1ErrorResponse} for status in statuses}


router = APIRouter(responses=_errors(400, 401, 403, 413, 500))
logger = logging.getLogger(__name__)
MAX_BODY_BYTES = 10 * 1024 * 1024

_AUTH_ERRORS = {
    "INVALID_API_KEY": (401, "Invalid API key"),
    "API_KEY_DISABLED": (401, "API key is disabled"),
    "API_KEY_EXPIRED": (401, "API key has expired"),
    "IP_RESTRICTED": (403, "Client IP is not allowed"),
    "SCOPE_FORBIDDEN": (403, "API key lacks the required scope"),
}
_PROVIDER_ERRORS = {
    provider_service.ProviderBadRequestError: (400, "BAD_REQUEST"),
    provider_service.ProviderHandleNotFoundError: (404, "HANDLE_NOT_FOUND"),
    provider_service.ProviderUnsupportedError: (501, "PROVIDER_UNSUPPORTED"),
    provider_service.ProviderUpstreamError: (502, "PROVIDER_UPSTREAM_ERROR"),
    provider_service.ProviderUnavailableError: (503, "PROVIDER_UNAVAILABLE"),
    provider_service.ProviderTimeoutError: (504, "PROVIDER_TIMEOUT"),
}
_REDACTED_RESPONSE_KEYS = {"token", "text", "code", "link", "proxy_url", "raw"}


class V1ApiError(Exception):
    def __init__(self, status_code: int, code: str, message: str):
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message


def is_v1_path(path: str) -> bool:
    return path == "/v1" or path.startswith("/v1/")


def v1_error_response(request: Request, error: V1ApiError) -> JSONResponse:
    request.state.error = error.code
    return JSONResponse(
        {"code": error.code, "message": error.message, "request_id": request.state.request_id},
        status_code=error.status_code,
    )


async def handle_v1_error(request: Request, error: V1ApiError) -> JSONResponse:
    return v1_error_response(request, error)


async def handle_v1_http_error(request: Request, error: HTTPException) -> JSONResponse:
    status = error.status_code
    codes = {400: "BAD_REQUEST", 404: "NOT_FOUND", 405: "METHOD_NOT_ALLOWED"}
    message = str(error.detail) if status < 500 else "Internal server error"
    response = v1_error_response(request, V1ApiError(status, codes.get(status, "HTTP_ERROR"), message))
    if error.headers:
        response.headers.update(error.headers)
    return response


async def handle_v1_validation_error(request: Request, _error: RequestValidationError) -> JSONResponse:
    return v1_error_response(request, V1ApiError(400, "BAD_REQUEST", "Invalid request parameters"))


async def _read_limited_body(request: Request) -> bytes:
    too_large = V1ApiError(413, "REQUEST_BODY_TOO_LARGE", "Request body exceeds 10 MiB")
    length = request.headers.get("content-length")
    if length is not None:
        try:
            declared_size = int(length)
        except ValueError:
            raise V1ApiError(400, "BAD_REQUEST", "Invalid Content-Length") from None
        if declared_size > MAX_BODY_BYTES:
            raise too_large
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > MAX_BODY_BYTES:
            raise too_large
        body.extend(chunk)
    return bytes(body)


async def _authenticate(request: Request, client_ip: str, required_scope: str | None) -> None:
    credential = request.headers.get("x-api-key", "").strip()
    if not credential:
        parts = request.headers.get("authorization", "").split(maxsplit=1)
        if len(parts) == 2 and parts[0].lower() == "bearer":
            credential = parts[1].strip()
    if not credential:
        raise V1ApiError(401, "API_KEY_REQUIRED", "API key is required")
    if len(credential.encode("utf-8")) > 128:
        raise V1ApiError(401, "INVALID_API_KEY", "Invalid API key")
    result = await run_in_threadpool(api_keys.authenticate, credential, client_ip, required_scope)
    request.state.api_key_id = result.api_key_id
    if result.error_code:
        status, message = _AUTH_ERRORS[result.error_code]
        raise V1ApiError(status, result.error_code, message)
    request.state.scopes = result.scopes
    await run_in_threadpool(api_keys.touch_last_used, result.api_key_id)


class V1GatewayMiddleware:
    def __init__(self, app: ASGIApp):
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if (
            scope["type"] != "http"
            or not is_v1_path(scope["path"])
            or (scope["method"] == "GET" and scope["path"] in {"/v1/openapi.json", "/v1/docs"})
        ):
            await self.app(scope, receive, send)
            return

        request = Request(scope, receive)
        state = request.state
        state.request_id = f"req_{secrets.token_hex(12)}"
        state.started_at = perf_counter()
        state.api_key_id = None
        state.request_summary = {}
        domain = scope["path"].split("/", 3)[2] if scope["path"].startswith("/v1/") else ""
        if domain == "proxies":
            domain = "proxy"
        state.provider_type = domain if domain in api_keys.PROVIDER_TYPES else ""
        state.action = "discover" if scope["path"] == "/v1/providers" else ""
        client_ip = request.headers.get("x-forwarded-for", "").split(",", 1)[0].strip()
        if not client_ip and request.client:
            client_ip = request.client.host
        body: bytes | None = None
        started = False

        async def replay() -> Message:
            nonlocal body
            if body is None:
                return await receive()
            message = {"type": "http.request", "body": body, "more_body": False}
            body = None
            return message

        async def audit(status: int) -> None:
            try:
                await run_in_threadpool(
                    provider_api_logs.write_log,
                    request_id=state.request_id,
                    method=request.method,
                    path=scope["path"],
                    status_code=status,
                    latency_ms=round((perf_counter() - state.started_at) * 1000),
                    api_key_id=state.api_key_id,
                    client_ip=client_ip,
                    provider_type=state.provider_type,
                    provider_key=getattr(state, "provider_key", ""),
                    action=state.action,
                    session_id=getattr(state, "session_id", None),
                    error=getattr(state, "error", ""),
                    request_summary=getattr(state, "request_summary", None),
                    response_summary=getattr(state, "response_summary", None),
                )
            except Exception:
                logger.error("Failed to persist provider API audit log %s", state.request_id)

        async def send_with_audit(message: Message) -> None:
            nonlocal started
            if message["type"] == "http.response.start":
                await audit(message["status"])
                MutableHeaders(scope=message)["X-Request-Id"] = state.request_id
                started = True
            await send(message)

        try:
            if {"key", "api_key"}.intersection(request.query_params):
                raise V1ApiError(400, "QUERY_API_KEY_FORBIDDEN", "Send API keys in request headers only")
            body = await _read_limited_body(request)
            if body:
                try:
                    parsed = json.loads(body)
                    if isinstance(parsed, dict):
                        state.request_summary = parsed
                except (UnicodeDecodeError, json.JSONDecodeError):
                    raise V1ApiError(400, "BAD_REQUEST", "Request body must be valid JSON") from None
            await _authenticate(request, client_ip, state.provider_type or None)
            call_scope = dict(scope)
            call_scope["headers"] = [
                (name, value) for name, value in scope["headers"] if name.lower() != b"content-length"
            ] + [(b"content-length", str(len(body)).encode("ascii"))]
            await self.app(call_scope, replay, send_with_audit)
        except ClientDisconnect:
            await audit(499)
        except V1ApiError as error:
            if started:
                raise
            await v1_error_response(request, error)(scope, receive, send_with_audit)
        except Exception:
            if started:
                raise
            logger.error("Provider API request failed %s", state.request_id)
            error = V1ApiError(500, "INTERNAL_ERROR", "Internal server error")
            await v1_error_response(request, error)(scope, receive, send_with_audit)


def _run(
    request: Request,
    action: str,
    provider_type: str,
    operation,
    summary: dict,
    session_id: str | None = None,
) -> dict:
    request.state.action = action
    request.state.provider_type = provider_type
    request.state.request_summary = {"action": action, **summary}
    try:
        result = operation()
    except tuple(_PROVIDER_ERRORS) as exc:
        status, code = _PROVIDER_ERRORS[type(exc)]
        raise V1ApiError(status, code, str(exc)) from exc
    request.state.provider_key = result.get("provider_key", result.get("source", ""))
    request.state.session_id = result.get("session_id", result.get("mailbox_id", result.get("id", session_id)))
    request.state.response_summary = {
        key: value.isoformat() if isinstance(value, datetime) else value
        for key, value in result.items()
        if key not in _REDACTED_RESPONSE_KEYS
    }
    return result


class ProviderInfo(BaseModel):
    provider_type: str = Field(description="服务域类型（mailbox/sms/captcha/proxy/vision）")
    provider_key: str = Field(description="Provider 唯一标识键")
    label: str = Field(description="Provider 展示名称")
    description: str = Field(description="Provider 说明")
    is_default: bool = Field(description="是否为该服务域的默认 Provider")


class ProvidersResponse(BaseModel):
    items: list[ProviderInfo] = Field(description="当前 API Key 可访问的已启用 Provider 列表")


@router.get("/providers", response_model=ProvidersResponse, tags=["Providers"], summary="查询已授权的 Provider 列表")
def discover_providers(request: Request, provider_type: str | None = None):
    """按当前 API Key 权限范围返回已启用的外部服务 Provider，可选按服务域过滤。"""
    items = api_keys.discover_providers(request.state.scopes, provider_type)
    request.state.response_summary = {"count": len(items)}
    if provider_type in api_keys.PROVIDER_TYPES:
        request.state.provider_type = provider_type
    return {"items": items}


class ProviderRequest(BaseModel):
    provider_key: str | None = Field(default=None, description="指定 Provider 标识；留空则按默认配置与回退策略自动选择")


class MailboxAllocateRequest(ProviderRequest):
    action: Literal["allocate"] = Field(default="allocate", description="固定动作标识 allocate")


class MailboxAccountResponse(BaseModel):
    mailbox_id: str = Field(description="服务端生成的邮箱会话句柄（如 mbx_...）")
    email: str = Field(description="分配得到的邮箱地址")
    provider_key: str = Field(description="实际使用的邮箱 Provider 标识")
    expires_at: datetime = Field(description="会话句柄过期时间（UTC）")


class WaitRequest(BaseModel):
    timeout: StrictInt = Field(default=120, ge=1, le=180, description="最长等待秒数（1-180）")


class MailboxWaitRequest(WaitRequest):
    keyword: str = Field(default="", description="邮件筛选关键词（匹配发件人、主题或正文）")
    ignore_existing: StrictBool = Field(default=False, description="为 true 时忽略等待前已存在的历史邮件")


class MailboxCodeRequest(MailboxWaitRequest):
    action: Literal["wait_code"] = Field(default="wait_code", description="固定动作标识 wait_code")
    code_pattern: str | None = Field(default=None, description="自定义验证码提取正则表达式（可选）")


class MailboxLinkRequest(MailboxWaitRequest):
    action: Literal["wait_link"] = Field(default="wait_link", description="固定动作标识 wait_link")


class CodeResponse(BaseModel):
    code: str = Field(description="提取到的验证码")


class LinkResponse(BaseModel):
    link: str = Field(description="提取到的验证链接")


@router.post(
    "/mailbox/accounts", status_code=201, response_model=MailboxAccountResponse,
    tags=["Mailbox"], summary="分配临时邮箱账号", responses=_errors(502, 503),
)
def allocate_mailbox(request: Request, body: MailboxAllocateRequest = Body(default_factory=MailboxAllocateRequest)):
    """分配一个临时邮箱并持久化会话句柄，用于后续等待验证码或验证链接。"""
    return _run(
        request,
        body.action,
        "mailbox",
        lambda: provider_service.allocate_mailbox(request.state.api_key_id, body.provider_key),
        {"provider_key": body.provider_key},
    )


@router.post(
    "/mailbox/accounts/{mailbox_id}/wait-code", response_model=CodeResponse, tags=["Mailbox"],
    summary="等待邮箱验证码", responses=_errors(404, 501, 502, 504),
)
def wait_mailbox_code(
    mailbox_id: str, request: Request, body: MailboxCodeRequest = Body(default_factory=MailboxCodeRequest),
):
    """阻塞轮询指定邮箱会话，直到收到匹配的验证码或超时。"""
    return _run(
        request,
        body.action,
        "mailbox",
        lambda: provider_service.wait_mailbox_code(
            mailbox_id,
            api_key_id=request.state.api_key_id,
            keyword=body.keyword,
            timeout=body.timeout,
            code_pattern=body.code_pattern,
            ignore_existing=body.ignore_existing,
        ),
        {"keyword": body.keyword},
    )


@router.post(
    "/mailbox/accounts/{mailbox_id}/wait-link", response_model=LinkResponse, tags=["Mailbox"],
    summary="等待邮箱验证链接", responses=_errors(404, 501, 502, 504),
)
def wait_mailbox_link(
    mailbox_id: str, request: Request, body: MailboxLinkRequest = Body(default_factory=MailboxLinkRequest),
):
    """阻塞轮询指定邮箱会话，直到提取到匹配的验证链接或超时。"""
    return _run(
        request,
        body.action,
        "mailbox",
        lambda: provider_service.wait_mailbox_link(
            mailbox_id,
            api_key_id=request.state.api_key_id,
            keyword=body.keyword,
            timeout=body.timeout,
            ignore_existing=body.ignore_existing,
        ),
        {"keyword": body.keyword},
    )


class TurnstileRequest(ProviderRequest):
    action: Literal["solve_turnstile"] = Field(default="solve_turnstile", description="固定动作标识 solve_turnstile")
    page_url: str = Field(description="目标页面 URL")
    site_key: str = Field(description="Cloudflare Turnstile 站点密钥")


class TurnstileResponse(BaseModel):
    token: str = Field(description="求解得到的 Turnstile Token")
    provider_key: str = Field(description="实际使用的验证码 Provider 标识")


class ImageCaptchaRequest(ProviderRequest):
    action: Literal["solve_image"] = Field(default="solve_image", description="固定动作标识 solve_image")
    image_b64: str = Field(description="Base64 编码的验证码图片数据")


class ImageCaptchaResponse(BaseModel):
    text: str = Field(description="识别出的图片验证码文本")
    provider_key: str = Field(description="实际使用的验证码 Provider 标识")


@router.post(
    "/captcha/turnstile", response_model=TurnstileResponse, tags=["Captcha"],
    summary="求解 Turnstile 验证码", responses=_errors(501, 502, 503, 504),
)
def solve_turnstile(request: Request, body: TurnstileRequest):
    """调用已启用的验证码 Provider 求解 Cloudflare Turnstile 挑战。"""
    return _run(
        request,
        body.action,
        "captcha",
        lambda: provider_service.solve_turnstile(body.page_url, body.site_key, body.provider_key),
        {"provider_key": body.provider_key},
    )


@router.post(
    "/captcha/image", response_model=ImageCaptchaResponse, tags=["Captcha"],
    summary="识别图片验证码", responses=_errors(501, 502, 503, 504),
)
def solve_image(request: Request, body: ImageCaptchaRequest):
    """识别 Base64 图片验证码并返回识别文本。"""
    return _run(
        request,
        body.action,
        "captcha",
        lambda: provider_service.solve_image(body.image_b64, body.provider_key),
        {"provider_key": body.provider_key},
    )


class SmsRentRequest(ProviderRequest):
    action: Literal["rent"] = Field(default="rent", description="固定动作标识 rent")
    service: str = Field(description="接码目标业务代码（如各接码平台定义的 service code）")
    country: str = Field(default="", description="国家/地区代码（留空则由 Provider 默认或自动选国）")


class SmsActivationResponse(BaseModel):
    id: str = Field(description="服务端生成的接码会话句柄（如 sms_...）")
    phone_number: str = Field(description="租用得到的手机号")
    country: str = Field(description="号码所属国家/地区代码")
    provider_key: str = Field(description="实际使用的接码 Provider 标识")
    expires_at: datetime = Field(description="接码会话过期时间（UTC）")


class SmsCodeRequest(WaitRequest):
    action: Literal["wait_code"] = Field(default="wait_code", description="固定动作标识 wait_code")


class SmsCompleteRequest(BaseModel):
    action: Literal["complete"] = Field(default="complete", description="固定动作标识 complete")


@router.post(
    "/sms/activations", status_code=201, response_model=SmsActivationResponse, tags=["SMS"],
    summary="租用接码手机号", responses=_errors(502, 503),
)
def rent_sms(request: Request, body: SmsRentRequest):
    """向接码 Provider 申请一个临时手机号并创建持久化接码会话。"""
    return _run(
        request,
        body.action,
        "sms",
        lambda: provider_service.rent_sms(request.state.api_key_id, body.service, body.country, body.provider_key),
        {"service": body.service, "country": body.country},
    )


@router.post(
    "/sms/activations/{activation_id}/wait-code", response_model=CodeResponse, tags=["SMS"],
    summary="等待短信验证码", responses=_errors(404, 502, 504),
)
def wait_sms_code(activation_id: str, request: Request, body: SmsCodeRequest = Body(default_factory=SmsCodeRequest)):
    """阻塞轮询指定接码会话，直到收到短信验证码或超时。"""
    return _run(
        request,
        body.action,
        "sms",
        lambda: provider_service.wait_sms_code(activation_id, api_key_id=request.state.api_key_id, timeout=body.timeout),
        {"timeout": body.timeout},
    )


@router.post(
    "/sms/activations/{activation_id}/complete", response_model=OkResponse, tags=["SMS"],
    summary="标记接码完成", responses=_errors(404, 502),
)
def complete_sms(
    activation_id: str, request: Request, body: SmsCompleteRequest = Body(default_factory=SmsCompleteRequest),
):
    """通知上游接码平台本次激活已完成，并关闭本地接码会话。"""
    return _run(
        request,
        body.action,
        "sms",
        lambda: provider_service.complete_sms(activation_id, api_key_id=request.state.api_key_id),
        {},
        activation_id,
    )


@router.delete(
    "/sms/activations/{activation_id}", response_model=OkResponse, tags=["SMS"],
    summary="取消并释放接码号码", responses=_errors(404, 502),
)
def cancel_sms(activation_id: str, request: Request):
    """向接码平台取消并释放已租用号码，同时将会话标记为已取消。"""
    return _run(
        request,
        "cancel",
        "sms",
        lambda: provider_service.cancel_sms(activation_id, api_key_id=request.state.api_key_id),
        {},
        activation_id,
    )


class ProxyLeaseRequest(ProviderRequest):
    action: Literal["acquire"] = Field(default="acquire", description="固定动作标识 acquire")
    allow_static_fallback: StrictBool = Field(default=True, description="动态代理不可用时是否允许回退到本地静态代理池")


class ProxyLeaseResponse(BaseModel):
    proxy_url: str = Field(description="获取到的可用代理地址（含协议、凭据与端口）")
    source: str = Field(description="代理来源标识（动态 Provider 键或静态代理池）")


@router.post(
    "/proxies/leases", response_model=ProxyLeaseResponse, tags=["Proxy"],
    summary="获取代理租约", responses=_errors(503),
)
def acquire_proxy(request: Request, body: ProxyLeaseRequest = Body(default_factory=ProxyLeaseRequest)):
    """从指定动态代理 Provider 或本地静态代理池获取一条可用代理地址。"""
    return _run(
        request,
        body.action,
        "proxy",
        lambda: provider_service.acquire_proxy(body.provider_key, body.allow_static_fallback),
        {"provider_key": body.provider_key},
    )


class VisionAnswerRequest(ProviderRequest):
    action: Literal["answer"] = Field(default="answer", description="固定动作标识 answer")
    prompt: str = Field(description="针对图片提出的问题提示词")
    images: list[str] = Field(min_length=1, description="Base64 编码的图片列表（至少 1 张）")
    timeout: StrictInt = Field(default=60, ge=1, le=120, description="识别超时秒数（1-120）")


class VisionAnswerResponse(BaseModel):
    answer: int | None = Field(description="解析出的数字选项答案（无法解析时为 null）")
    raw: str = Field(description="模型返回的原始文本内容")
    error: str = Field(description="错误信息（成功时为空字符串）")
    provider_key: str = Field(description="实际使用的视觉 Provider 标识")


@router.post(
    "/vision/answers", response_model=VisionAnswerResponse, tags=["Vision"],
    summary="多图视觉问答", responses=_errors(501, 502, 503, 504),
)
def answer_vision(request: Request, body: VisionAnswerRequest):
    """提交提示词与多张图片给视觉 Provider，返回解析后的答案与原始响应。"""
    return _run(
        request,
        body.action,
        "vision",
        lambda: provider_service.answer_vision(body.prompt, body.images, body.timeout, body.provider_key),
        {"provider_key": body.provider_key},
    )
