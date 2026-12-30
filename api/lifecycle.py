"""账号生命周期管理 API。"""
from __future__ import annotations

from fastapi import APIRouter
from pydantic import BaseModel, ConfigDict, StrictBool

from app.system.lifecycle import LifecycleService
from app.system.lifecycle_worker import lifecycle_worker

router = APIRouter(prefix="/lifecycle", tags=["lifecycle"])
service = LifecycleService()


class CheckRequest(BaseModel):
    platform: str = ""
    limit: int = 100


class RefreshRequest(BaseModel):
    platform: str = ""
    limit: int = 50


class WarningRequest(BaseModel):
    hours: int = 48


class LifecycleSettingsRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enabled: StrictBool = True
    warning: StrictBool = True
    check: StrictBool = True
    refresh: StrictBool = True
    cpa_sync: StrictBool = True


@router.get("/settings")
def get_settings():
    return service.get_settings()


@router.patch("/settings")
def update_settings(body: LifecycleSettingsRequest):
    return lifecycle_worker.update_settings(body.model_dump(exclude_unset=True))


@router.post("/check")
def trigger_validity_check(body: CheckRequest):
    """手动触发账号有效性批量检测。"""
    results = service.check_accounts_validity(platform=body.platform, limit=body.limit)
    return {"ok": True, "data": results}


@router.post("/refresh")
def trigger_token_refresh(body: RefreshRequest):
    """手动触发 token 批量刷新。"""
    results = service.refresh_expiring_tokens(platform=body.platform, limit=body.limit)
    return {"ok": True, "data": results}


@router.post("/warn")
def trigger_expiry_warning(body: WarningRequest):
    """手动触发过期预警扫描。"""
    results = service.flag_expiring_trials(hours_warning=body.hours)
    return {"ok": True, "data": results}


@router.get("/status")
def lifecycle_status():
    """返回生命周期管理器运行状态。"""
    return lifecycle_worker.get_status()
