from __future__ import annotations

import hashlib
import hmac
import os
import secrets

from fastapi import APIRouter, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel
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
    password: str = ""


class SessionCheckResponse(BaseModel):
    required: bool
    authenticated: bool


class SessionCreatedResponse(BaseModel):
    ok: bool
    token: str | None = None
    error: str | None = None


class SessionDeletedResponse(BaseModel):
    ok: bool


class SessionErrorResponse(BaseModel):
    ok: bool
    error: str


@router.get("/session", response_model=SessionCheckResponse, summary="Check authentication session", tags=["auth"])
def auth_check(request: Request):
    """Return whether the app requires a password and whether the caller is authenticated."""
    password = _get_password()
    return {
        "required": bool(password),
        "authenticated": _is_authenticated(request, password),
    }


@router.post("/session", response_model=SessionCreatedResponse, response_model_exclude_none=True, responses={200: {"model": SessionCreatedResponse}, 401: {"model": SessionErrorResponse}}, summary="Create authentication session", status_code=201, tags=["auth"])
def auth_login(request: Request, response: Response, body: LoginRequest | None = None):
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


@router.delete("/session", response_model=SessionDeletedResponse, summary="Delete authentication session", tags=["auth"])
def auth_logout(request: Request, response: Response):
    response.delete_cookie(
        key=_COOKIE_NAME,
        path=_COOKIE_PATH,
        httponly=True,
        samesite="lax",
        secure=_is_https_request(request),
    )
    return {"ok": True}
