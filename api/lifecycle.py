"""账号生命周期管理 API。"""
from __future__ import annotations

from fastapi import APIRouter
from pydantic import BaseModel

from application.lifecycle import LifecycleService
from services import lifecycle_worker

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
