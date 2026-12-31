import json
import logging
import secrets
from time import perf_counter

from fastapi import APIRouter, Request
from fastapi.exceptions import RequestValidationError
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse
from starlette.datastructures import MutableHeaders
from starlette.exceptions import HTTPException
from starlette.requests import ClientDisconnect
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.providers import api_keys, provider_api_logs

router = APIRouter(tags=["provider-v1"])
logger = logging.getLogger(__name__)
MAX_BODY_BYTES = 10 * 1024 * 1024
_AUTH_ERRORS = {
    "INVALID_API_KEY": (401, "Invalid API key"),
    "API_KEY_DISABLED": (401, "API key is disabled"),
    "API_KEY_EXPIRED": (401, "API key has expired"),
    "IP_RESTRICTED": (403, "Client IP is not allowed"),
    "SCOPE_FORBIDDEN": (403, "API key lacks the required scope"),
}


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
        if scope["type"] != "http" or not is_v1_path(scope["path"]):
            await self.app(scope, receive, send)
            return

        request = Request(scope, receive)
        state = request.state
        state.request_id = f"req_{secrets.token_hex(12)}"
        state.started_at = perf_counter()
        state.api_key_id = None
        state.request_summary = {}
        domain = scope["path"].split("/", 3)[2] if scope["path"].startswith("/v1/") else ""
        state.provider_type = domain if domain in api_keys.PROVIDER_TYPES else ""
        state.action = "discover" if scope["path"] == "/v1/providers" else ""
        # Deploy behind a proxy that overwrites X-Forwarded-For before using IP allowlists.
        client_ip = request.headers.get("x-forwarded-for", "").split(",", 1)[0].strip()
        if not client_ip and request.client:
            client_ip = request.client.host
        body = None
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
                    provider_api_logs.write_log, request_id=state.request_id,
                    method=request.method, path=scope["path"], status_code=status,
                    latency_ms=round((perf_counter() - state.started_at) * 1000),
                    api_key_id=state.api_key_id, client_ip=client_ip,
                    provider_type=state.provider_type, provider_key=getattr(state, "provider_key", ""),
                    action=state.action, session_id=getattr(state, "session_id", None),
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


@router.get("/providers")
def discover_providers(request: Request, provider_type: str | None = None):
    items = api_keys.discover_providers(request.state.scopes, provider_type)
    request.state.response_summary = {"count": len(items)}
    if provider_type in api_keys.PROVIDER_TYPES:
        request.state.provider_type = provider_type
    return {"items": items}
