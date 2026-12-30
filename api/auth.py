from __future__ import annotations

import os

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from starlette.middleware.base import BaseHTTPMiddleware

router = APIRouter(prefix="/auth", tags=["auth"])
_PUBLIC_PATHS = {"/api/health", "/api/ready"}


def _get_password() -> str:
    return os.environ.get("APP_PASSWORD", "").strip()


class AuthMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        password = _get_password()
        path = request.url.path
        if not password or path in _PUBLIC_PATHS or path.startswith("/api/auth/"):
            return await call_next(request)
        if not path.startswith("/api"):
            return await call_next(request)

        if request.headers.get("authorization") == f"Bearer {password}":
            return await call_next(request)
        if request.cookies.get("_auth") == password:
            return await call_next(request)

        return JSONResponse({"detail": "Unauthorized"}, status_code=401)


class LoginRequest(BaseModel):
    password: str = ""


@router.get("/check")
def auth_check():
    """Return whether the app requires a password."""
    return {"required": bool(_get_password())}


@router.post("/login")
def auth_login(body: LoginRequest):
    password = _get_password()
    if not password:
        return {"ok": True}
    if body.password == password:
        return {"ok": True, "token": password}
    return {"ok": False, "error": "密码错误"}
