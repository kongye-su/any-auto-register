from fastapi import APIRouter
from pydantic import BaseModel, Field, StrictBool

from app.system.system import SystemService

router = APIRouter(prefix="/system", tags=["system"])
service = SystemService()


class SolverSettingsRequest(BaseModel):
    autostart: StrictBool = Field(description="应用启动时是否自动拉起内置 Turnstile Solver")


class SolverStatusResponse(BaseModel):
    running: bool = Field(description="内置 Solver 当前是否运行中")
    autostart: bool = Field(description="是否已开启随应用自动启动")


class SolverSettingsResponse(BaseModel):
    autostart: bool = Field(description="更新后的自动启动开关状态")


class SolverRestartResponse(BaseModel):
    message: str = Field(description="重启操作反馈消息")


class ReleaseResponse(BaseModel):
    tag: str = Field(description="最新发行版标签")
    name: str = Field(description="发行版标题")
    html_url: str = Field(description="发布页链接")
    body: str = Field(description="更新说明")
    published_at: str = Field(description="发布时间")


class VersionResponse(BaseModel):
    current: str = Field(description="当前运行版本号")
    latest: ReleaseResponse | None = Field(description="远程最新发行版信息（未检测到时为 null）")
    has_update: bool = Field(description="是否存在可更新的新版本")


@router.patch("/solver", response_model=SolverSettingsResponse, summary="更新内置 Solver 配置", tags=["system"])
def update_solver_settings(body: SolverSettingsRequest):
    return service.set_solver_autostart(body.autostart)


@router.get("/solver", response_model=SolverStatusResponse, summary="查询内置 Solver 运行状态", tags=["system"])
def solver_status():
    return service.solver_status()


@router.post("/solver/restarts", response_model=SolverRestartResponse, summary="重启内置 Solver 进程", tags=["system"])
def solver_restart():
    return service.restart_solver()


@router.get("/version", response_model=VersionResponse, summary="查询应用当前版本与更新信息", tags=["system"])
def get_version():
    return service.get_version()
