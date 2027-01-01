from __future__ import annotations

import hashlib
import hmac
import os
import secrets

from fastapi import APIRouter, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from starlette.middleware.base import BaseHTTPMiddleware

router = APIRouter(prefix="/auth", tags=["auth"])
_PUBLIC_PATHS = {"/api/health", "/api/ready"}
_PUBLIC_SESSION_METHODS = {"GET", "POST", "DELETE"}
_COOKIE_NAME = "_auth"
_COOKIE_PATH = "/api"
_TOKEN_VERSION = "v1"
_TOKEN_DOMAIN = "any-auto-register:auth-session:v1"


def _get_password() -> str:
    return os.environ.get("APP_PASSWORD", "").strip()


def _sign_nonce(password: str, nonce: str) -> str:
    message = f"{_TOKEN_DOMAIN}:{nonce}".encode("utf-8")
    return hmac.new(password.encode("utf-8"), message, hashlib.sha256).hexdigest()


def _issue_session_token(password: str) -> str:
    nonce = secrets.token_urlsafe(16)
    return f"{_TOKEN_VERSION}.{nonce}.{_sign_nonce(password, nonce)}"


def _verify_session_token(token: str | None, password: str) -> bool:
    if not token or not password:
        return False
    parts = token.split(".")
    if len(parts) != 3:
        return False
    version, nonce, provided_sig = parts
    if version != _TOKEN_VERSION or not nonce or not provided_sig:
        return False
    expected_sig = _sign_nonce(password, nonce)
    return hmac.compare_digest(expected_sig.encode("utf-8"), provided_sig.encode("utf-8"))


def _extract_bearer_token(request: Request) -> str | None:
    header = request.headers.get("authorization", "").strip()
    if not header:
        return None
    scheme, sep, value = header.partition(" ")
    if not sep or scheme.lower() != "bearer":
        return None
    token = value.strip()
    return token or None


def _is_authenticated(request: Request, password: str) -> bool:
    if not password:
        return True
    if _verify_session_token(_extract_bearer_token(request), password):
        return True
    if _verify_session_token(request.cookies.get(_COOKIE_NAME), password):
        return True
    return False


def _is_https_request(request: Request) -> bool:
    forwarded = request.headers.get("x-forwarded-proto", "").split(",")[0].strip().lower()
    return request.url.scheme == "https" or forwarded == "https"


class AuthMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        password = _get_password()
        path = request.url.path
        if (
            not password
            or path in _PUBLIC_PATHS
            or (path == "/api/auth/session" and request.method in _PUBLIC_SESSION_METHODS)
        ):
            return await call_next(request)
        if not path.startswith("/api"):
            return await call_next(request)

        if _is_authenticated(request, password):
            return await call_next(request)

        return JSONResponse({"detail": "Unauthorized"}, status_code=401)


class LoginRequest(BaseModel):
    password: str = Field(default="", description="管理端访问密码（与环境变量 APP_PASSWORD 校验）")


class SessionCheckResponse(BaseModel):
    required: bool = Field(description="当前服务是否启用了密码保护")
    authenticated: bool = Field(description="当前请求是否已通过会话认证")


class SessionCreatedResponse(BaseModel):
    ok: bool = Field(description="登录是否成功")
    token: str | None = Field(default=None, description="派生会话令牌（可用于 Authorization: Bearer，绝非明文密码）")
    error: str | None = Field(default=None, description="失败原因说明")


class SessionDeletedResponse(BaseModel):
    ok: bool = Field(description="登出是否成功")


class SessionErrorResponse(BaseModel):
    ok: bool = Field(description="固定为 false")
    error: str = Field(description="认证失败提示")


@router.get("/session", response_model=SessionCheckResponse, summary="检查当前认证会话状态", tags=["auth"])
def auth_check(request: Request):
    """返回服务是否要求密码登录，以及当前请求是否已携带有效会话凭据。"""
    password = _get_password()
    return {
        "required": bool(password),
        "authenticated": _is_authenticated(request, password),
    }


@router.post(
    "/session",
    response_model=SessionCreatedResponse,
    response_model_exclude_none=True,
    responses={
        200: {"model": SessionCreatedResponse, "description": "未启用密码保护时直接返回成功"},
        201: {"model": SessionCreatedResponse, "description": "密码校验通过，已签发会话令牌并写入 _auth Cookie"},
        401: {"model": SessionErrorResponse, "description": "密码错误"},
    },
    summary="创建认证会话（登录）",
    status_code=201,
    tags=["auth"],
)
def auth_login(request: Request, response: Response, body: LoginRequest | None = None):
    """校验管理密码，成功后返回派生会话令牌并下发 HttpOnly `_auth` Cookie。"""
    password = _get_password()
    if not password:
        response.status_code = 200
        return {"ok": True}
    if body is not None and hmac.compare_digest(
        body.password.encode("utf-8"), password.encode("utf-8")
    ):
        token = _issue_session_token(password)
        response.set_cookie(
            key=_COOKIE_NAME,
            value=token,
            httponly=True,
            samesite="lax",
            path=_COOKIE_PATH,
            secure=_is_https_request(request),
        )
        return {"ok": True, "token": token}
    return JSONResponse({"ok": False, "error": "密码错误"}, status_code=401)


@router.delete("/session", response_model=SessionDeletedResponse, summary="注销当前认证会话（登出）", tags=["auth"])
def auth_logout(request: Request, response: Response):
    """清除浏览器侧 `_auth` 会话 Cookie。"""
    response.delete_cookie(
        key=_COOKIE_NAME,
        path=_COOKIE_PATH,
        httponly=True,
        samesite="lax",
        secure=_is_https_request(request),
    )
    return {"ok": True}
