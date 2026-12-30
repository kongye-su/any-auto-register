"""注册成功率仪表盘 API。"""
from fastapi import APIRouter

from application.stats import StatsService

router = APIRouter(prefix="/stats", tags=["stats"])
service = StatsService()


@router.get("/overview")
def stats_overview():
    return service.overview()


@router.get("/by-platform")
def stats_by_platform():
    return service.by_platform()


@router.get("/by-day")
def stats_by_day(days: int = 30, platform: str = ""):
    return service.by_day(days, platform)


@router.get("/by-proxy")
def stats_by_proxy():
    return service.by_proxy()


@router.get("/errors")
def stats_errors(days: int = 7, platform: str = "", limit: int = 20):
    return service.errors(days, platform, limit)
