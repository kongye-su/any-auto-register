import os
import sys
from contextlib import asynccontextmanager

# 把 stdout/stderr 强制成 utf-8（Windows 中文版默认是 gbk，碰到 ✗ ✓ 等
# 非 GBK 字符会抛 UnicodeEncodeError 让进程崩溃）。errors="replace" 双保险，
# 任何编码失败的字符替换成 ? 而不是抛错。
# 同时设置 PYTHONUTF8 环境变量，确保子进程也使用 UTF-8。
os.environ.setdefault("PYTHONUTF8", "1")
for _stream in (sys.stdout, sys.stderr):
    if _stream is not None and hasattr(_stream, "reconfigure"):
        try:
            _stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass

from fastapi import FastAPI, Request
from fastapi.exception_handlers import http_exception_handler, request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.openapi.docs import get_swagger_ui_html
from fastapi.responses import FileResponse
from fastapi.routing import APIRoute
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException
from starlette.routing import Match

from api.account_checks import router as account_checks_router
from api.accounts import router as accounts_router
from api.actions import router as actions_router
from api.api_keys import router as api_keys_router
from api.auth import AuthMiddleware
from api.auth import router as auth_router
from api.config import router as config_router
from api.health import router as health_router
from api.lifecycle import router as lifecycle_router
from api.oauth import router as oauth_router
from api.openapi import build_api_openapi, build_v1_openapi
from api.platforms import router as platforms_router
from api.provider_definitions import router as provider_definitions_router
from api.provider_settings import router as provider_settings_router
from api.provider_v1 import (
    V1ApiError,
    V1GatewayMiddleware,
    handle_v1_error,
    handle_v1_http_error,
    handle_v1_validation_error,
    is_v1_path,
    router as provider_v1_router,
)
from api.provider_workbench import router as provider_workbench_router
from api.proxies import router as proxies_router
from api.sms import router as sms_router
from api.stats import router as stats_router
from api.system import router as system_router
from api.task_commands import router as task_commands_router
from api.task_logs import router as task_logs_router
from api.tasks import router as tasks_router
from db.database import init_db
from db.provider_definitions_repository import ProviderDefinitionsRepository
from app.platforms.platform_runtime import PlatformRuntime
from app.providers.provider_factory import shutdown_all, startup_all
from app.system.lifecycle_worker import lifecycle_worker
from app.tasks.task_runtime import task_runtime


def seed_provider_definitions() -> None:
    ProviderDefinitionsRepository().ensure_seeded()


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    seed_provider_definitions()
    print("[OK] 数据库初始化完成")
    print(f"[OK] 已加载平台: {[p.name for p in PlatformRuntime().list_platforms()]}")
    try:
        startup_all()
        task_runtime.start()
        lifecycle_worker.start()
        yield
    finally:
        lifecycle_worker.stop()
        task_runtime.stop()
        shutdown_all()


app = FastAPI(title="Account Manager", version="2.0.0", lifespan=lifespan)

app.add_middleware(AuthMiddleware)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)
app.add_middleware(V1GatewayMiddleware)
app.add_exception_handler(V1ApiError, handle_v1_error)


@app.exception_handler(HTTPException)
async def handle_http_error(request: Request, error: HTTPException):
    if is_v1_path(request.url.path):
        return await handle_v1_http_error(request, error)
    return await http_exception_handler(request, error)


@app.exception_handler(RequestValidationError)
async def handle_request_validation_error(request: Request, error: RequestValidationError):
    if is_v1_path(request.url.path):
        return await handle_v1_validation_error(request, error)
    return await request_validation_exception_handler(request, error)

app.include_router(accounts_router, prefix="/api")
app.include_router(account_checks_router, prefix="/api")
app.include_router(actions_router, prefix="/api")
app.include_router(api_keys_router, prefix="/api")
app.include_router(auth_router, prefix="/api")
app.include_router(config_router, prefix="/api")
app.include_router(health_router, prefix="/api")
app.include_router(lifecycle_router, prefix="/api")
app.include_router(oauth_router, prefix="/api")
app.include_router(platforms_router, prefix="/api")
app.include_router(provider_definitions_router, prefix="/api")
app.include_router(provider_settings_router, prefix="/api")
app.include_router(proxies_router, prefix="/api")
app.include_router(sms_router, prefix="/api")
app.include_router(stats_router, prefix="/api")
app.include_router(tasks_router, prefix="/api")
app.include_router(task_commands_router, prefix="/api")
app.include_router(task_logs_router, prefix="/api")
app.include_router(system_router, prefix="/api")
app.include_router(provider_v1_router, prefix="/v1")
app.include_router(provider_workbench_router, prefix="/api")


@app.get("/v1/openapi.json", include_in_schema=False)
def v1_openapi():
    return build_v1_openapi(app)


@app.get("/v1/docs", include_in_schema=False)
def v1_swagger_ui():
    return get_swagger_ui_html(openapi_url="/v1/openapi.json", title=f"{app.title} - 外部服务 API (/v1)")


@app.get("/api/openapi.json", include_in_schema=False)
def api_openapi():
    return build_api_openapi(app)


@app.get("/api/docs", include_in_schema=False)
def api_swagger_ui():
    return get_swagger_ui_html(openapi_url="/api/openapi.json", title=f"{app.title} - 管理端 API (/api)")


_static_dir = os.path.join(os.path.dirname(__file__), "static")
if os.path.isdir(_static_dir):
    app.mount("/assets", StaticFiles(directory=os.path.join(_static_dir, "assets")), name="assets")

    def _is_api_path(path: str) -> bool:
        return path == "/api" or path.startswith("/api/")

    class _SpaRoute(APIRoute):
        def matches(self, scope):
            match, child_scope = super().matches(scope)
            # The SPA's GET catch-all must not turn unmatched /v1 or /api non-GETs into 405s.
            if match == Match.PARTIAL and (is_v1_path(scope["path"]) or _is_api_path(scope["path"])):
                return Match.NONE, {}
            return match, child_scope

    def spa_fallback(full_path: str):
        path = f"/{full_path}"
        if is_v1_path(path):
            raise V1ApiError(404, "NOT_FOUND", "Not Found")
        if _is_api_path(path):
            raise HTTPException(404, "Not Found")
        return FileResponse(os.path.join(_static_dir, "index.html"))

    app.router.add_api_route(
        "/{full_path:path}", spa_fallback, methods=["GET"],
        include_in_schema=False, route_class_override=_SpaRoute,
    )


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="0.0.0.0", port=8000)
