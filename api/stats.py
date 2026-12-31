"""注册成功率仪表盘 API。"""
from fastapi import APIRouter
from pydantic import BaseModel

from app.system.stats import StatsService

router = APIRouter(prefix="/stats", tags=["stats"])
service = StatsService()


class StatsOverviewResponse(BaseModel):
    total_registrations: int
    success: int
    failed: int
    success_rate: float
    total_accounts: int
    account_distribution: dict[str, int]


class StatsGroupResponse(BaseModel):
    success: int
    failed: int
    total: int
    success_rate: float


class PlatformStatsResponse(StatsGroupResponse):
    platform: str


class DayStatsResponse(StatsGroupResponse):
    date: str


class ProxyStatsResponse(BaseModel):
    id: int
    url: str
    success: int
    fail: int
    total: int
    success_rate: float
    is_active: bool


class StatsErrorResponse(BaseModel):
    error: str
    count: int


@router.get("/overview", response_model=StatsOverviewResponse, summary="Get registration overview statistics", tags=["stats"])
def stats_overview():
    return service.overview()


@router.get("/by-platform", response_model=list[PlatformStatsResponse], summary="Get statistics by platform", tags=["stats"])
def stats_by_platform():
    return service.by_platform()


@router.get("/by-day", response_model=list[DayStatsResponse], summary="Get statistics by day", tags=["stats"])
def stats_by_day(days: int = 30, platform: str = ""):
    return service.by_day(days, platform)


@router.get("/by-proxy", response_model=list[ProxyStatsResponse], summary="Get statistics by proxy", tags=["stats"])
def stats_by_proxy():
    return service.by_proxy()


@router.get("/errors", response_model=list[StatsErrorResponse], summary="Get registration errors", tags=["stats"])
def stats_errors(days: int = 7, platform: str = "", limit: int = 20):
    return service.errors(days, platform, limit)
