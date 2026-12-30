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

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from api.account_checks import router as account_checks_router
from api.accounts import router as accounts_router
from api.actions import router as actions_router
from api.auth import AuthMiddleware
from api.auth import router as auth_router
from api.config import router as config_router
from api.health import router as health_router
from api.lifecycle import router as lifecycle_router
from api.oauth import router as oauth_router
from api.platforms import router as platforms_router
from api.provider_definitions import router as provider_definitions_router
from api.provider_settings import router as provider_settings_router
from api.proxies import router as proxies_router
from api.sms import router as sms_router
from api.stats import router as stats_router
from api.system import router as system_router
from api.task_commands import router as task_commands_router
from api.task_logs import router as task_logs_router
from api.tasks import router as tasks_router
from db.config_store import config_store
from db.database import init_db
from db.provider_definitions_repository import ProviderDefinitionsRepository
from platforms.registry import list_platforms, load_all
from providers.captcha import solver_manager
from providers.registry import load_all as load_providers
from providers.registry import shutdown_all, startup_all
from app.system.lifecycle_worker import lifecycle_worker
from app.tasks.task_runtime import task_runtime


def seed_provider_definitions() -> None:
    ProviderDefinitionsRepository().ensure_seeded()


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    seed_provider_definitions()
    load_all()
    load_providers()
    print("[OK] 数据库初始化完成")
    print(f"[OK] 已加载平台: {[p['name'] for p in list_platforms()]}")
    try:
        startup_all(autostart_solver=config_store.get(solver_manager.AUTOSTART_KEY) == "true")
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

app.include_router(accounts_router, prefix="/api")
app.include_router(account_checks_router, prefix="/api")
app.include_router(actions_router, prefix="/api")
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


_static_dir = os.path.join(os.path.dirname(__file__), "static")
if os.path.isdir(_static_dir):
    app.mount("/assets", StaticFiles(directory=os.path.join(_static_dir, "assets")), name="assets")

    @app.get("/{full_path:path}", include_in_schema=False)
    def spa_fallback(full_path: str):
        return FileResponse(os.path.join(_static_dir, "index.html"))


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="0.0.0.0", port=8000)
