"""注册成功率仪表盘 API。"""
from fastapi import APIRouter
from pydantic import BaseModel, Field

from app.system.stats import StatsService

router = APIRouter(prefix="/stats", tags=["stats"])
service = StatsService()


class StatsOverviewResponse(BaseModel):
    total_registrations: int = Field(description="累计注册尝试总次数")
    success: int = Field(description="注册成功次数")
    failed: int = Field(description="注册失败次数")
    success_rate: float = Field(description="整体注册成功率（百分比）")
    total_accounts: int = Field(description="当前账号总数")
    account_distribution: dict[str, int] = Field(description="各平台账号数量分布")


class StatsGroupResponse(BaseModel):
    success: int = Field(description="成功次数")
    failed: int = Field(description="失败次数")
    total: int = Field(description="总次数")
    success_rate: float = Field(description="成功率（百分比）")


class PlatformStatsResponse(StatsGroupResponse):
    platform: str = Field(description="平台标识")


class DayStatsResponse(StatsGroupResponse):
    date: str = Field(description="统计日期（YYYY-MM-DD）")


class ProxyStatsResponse(BaseModel):
    id: int = Field(description="代理 ID")
    url: str = Field(description="代理地址")
    success: int = Field(description="成功次数")
    fail: int = Field(description="失败次数")
    total: int = Field(description="总使用次数")
    success_rate: float = Field(description="成功率（百分比）")
    is_active: bool = Field(description="当前是否启用")


class StatsErrorResponse(BaseModel):
    error: str = Field(description="错误原因文本")
    count: int = Field(description="出现次数")


@router.get("/overview", response_model=StatsOverviewResponse, summary="获取注册总览统计", tags=["stats"])
def stats_overview():
    return service.overview()


@router.get("/by-platform", response_model=list[PlatformStatsResponse], summary="按平台获取注册统计", tags=["stats"])
def stats_by_platform():
    return service.by_platform()


@router.get("/by-day", response_model=list[DayStatsResponse], summary="按天获取注册趋势统计", tags=["stats"])
def stats_by_day(days: int = 30, platform: str = ""):
    return service.by_day(days, platform)


@router.get("/by-proxy", response_model=list[ProxyStatsResponse], summary="按代理获取成功率统计", tags=["stats"])
def stats_by_proxy():
    return service.by_proxy()


@router.get("/errors", response_model=list[StatsErrorResponse], summary="获取注册高频错误排行", tags=["stats"])
def stats_errors(days: int = 7, platform: str = "", limit: int = 20):
    return service.errors(days, platform, limit)
