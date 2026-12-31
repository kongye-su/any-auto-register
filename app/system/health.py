from __future__ import annotations

from sqlalchemy import text
from sqlmodel import Session

from app.platforms.platform_runtime import PlatformRuntime
from app.providers.provider_factory import is_solver_running
from db.database import engine


class HealthService:
    def health(self) -> dict:
        return {"ok": True, "service": "account-manager-v2"}

    def readiness(self) -> dict:
        db_ok = False
        db_error = ""
        registry_ok = False
        registry_error = ""
        try:
            with Session(engine) as session:
                session.exec(text("SELECT 1"))
            db_ok = True
        except Exception as exc:
            db_error = str(exc)

        try:
            platform_count = len(PlatformRuntime().list_platforms())
            registry_ok = True
        except Exception as exc:
            platform_count = 0
            registry_error = str(exc)

        return {
            "ok": db_ok and registry_ok,
            "database": {"ok": db_ok, "error": db_error},
            "registry": {"ok": registry_ok, "platform_count": platform_count, "error": registry_error},
            "solver": {"running": is_solver_running()},
        }
