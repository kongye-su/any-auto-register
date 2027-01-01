"""账号生命周期管理 API。"""
from __future__ import annotations

from fastapi import APIRouter
from pydantic import BaseModel, ConfigDict, Field, StrictBool

from app.system.lifecycle import LifecycleService
from app.system.lifecycle_worker import lifecycle_worker

router = APIRouter(prefix="/lifecycle", tags=["lifecycle"])
service = LifecycleService()


class CheckRequest(BaseModel):
    platform: str = Field(default="", description="目标平台（留空表示全部平台）")
    limit: int = Field(default=100, description="单次最多检测账号数")


class RefreshRequest(BaseModel):
    platform: str = Field(default="", description="目标平台（留空表示全部平台）")
    limit: int = Field(default=50, description="单次最多刷新令牌账号数")


class WarningRequest(BaseModel):
    hours: int = Field(default=48, description="试用期到期预警提前小时数")


class LifecycleSettingsRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enabled: StrictBool = Field(default=True, description="是否启用后台生命周期总开关")
    warning: StrictBool = Field(default=True, description="是否启用到期预警扫描")
    check: StrictBool = Field(default=True, description="是否启用定期有效性检测")
    refresh: StrictBool = Field(default=True, description="是否启用即将过期令牌自动刷新")
    cpa_sync: StrictBool = Field(default=True, description="是否启用 CPA 同步")


class LifecycleSettingsResponse(BaseModel):
    enabled: bool = Field(description="生命周期总开关")
    warning: bool = Field(description="到期预警开关")
    check: bool = Field(description="定期有效性检测开关")
    refresh: bool = Field(description="令牌自动刷新开关")
    cpa_sync: bool = Field(description="CPA 同步开关")


class LifecycleStatusResponse(BaseModel):
    running: bool = Field(description="生命周期后台线程是否运行中")
    check_interval_hours: float = Field(description="有效性检测轮询间隔（小时）")
    refresh_interval_hours: float = Field(description="令牌刷新轮询间隔（小时）")
    warning_hours: int = Field(description="试用期到期预警窗口（小时）")


class LifecycleCountsResponse(BaseModel):
    ok: bool = Field(description="执行是否成功")
    data: dict[str, int] = Field(description="各类处理结果计数汇总")


@router.get("/settings", response_model=LifecycleSettingsResponse, summary="获取生命周期策略配置")
def get_settings():
    return service.get_settings()


@router.patch("/settings", response_model=LifecycleSettingsResponse, summary="更新生命周期策略配置")
def update_settings(body: LifecycleSettingsRequest):
    return lifecycle_worker.update_settings(body.model_dump(exclude_unset=True))


@router.post("/validity-checks", response_model=LifecycleCountsResponse, summary="手动触发账号有效性批量检测")
def trigger_validity_check(body: CheckRequest):
    """手动触发账号有效性批量检测。"""
    results = service.check_accounts_validity(platform=body.platform, limit=body.limit)
    return {"ok": True, "data": results}


@router.post("/token-refreshes", response_model=LifecycleCountsResponse, summary="手动触发即将过期令牌批量刷新")
def trigger_token_refresh(body: RefreshRequest):
    """手动触发 token 批量刷新。"""
    results = service.refresh_expiring_tokens(platform=body.platform, limit=body.limit)
    return {"ok": True, "data": results}


@router.post("/trial-warnings", response_model=LifecycleCountsResponse, summary="手动触发试用期到期预警扫描")
def trigger_expiry_warning(body: WarningRequest):
    """手动触发过期预警扫描。"""
    results = service.flag_expiring_trials(hours_warning=body.hours)
    return {"ok": True, "data": results}


@router.get("/status", response_model=LifecycleStatusResponse, summary="获取生命周期管理器运行状态")
def lifecycle_status():
    """返回生命周期管理器运行状态。"""
    return lifecycle_worker.get_status()
