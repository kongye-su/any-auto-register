from __future__ import annotations

from fastapi import APIRouter
from pydantic import BaseModel, Field

from app.system.health import HealthService

router = APIRouter(tags=["health"])
service = HealthService()


class HealthResponse(BaseModel):
    ok: bool = Field(description="服务进程是否存活")
    service: str = Field(description="服务名称标识")


class ReadinessCheckResponse(BaseModel):
    ok: bool = Field(description="检查项是否就绪")
    error: str = Field(description="失败时的错误信息")


class RegistryReadinessResponse(ReadinessCheckResponse):
    platform_count: int = Field(description="已加载的平台插件数量")


class SolverReadinessResponse(BaseModel):
    running: bool = Field(description="内置验证码 Solver 是否运行中")


class ReadinessResponse(BaseModel):
    ok: bool = Field(description="服务整体是否就绪")
    database: ReadinessCheckResponse = Field(description="数据库连接检查结果")
    registry: RegistryReadinessResponse = Field(description="平台注册表检查结果")
    solver: SolverReadinessResponse = Field(description="内置 Solver 运行状态")


@router.get("/health", response_model=HealthResponse, summary="存活健康检查", tags=["health"])
def health():
    """轻量级存活探针，免认证访问。"""
    return service.health()


@router.get("/ready", response_model=ReadinessResponse, summary="服务就绪检查", tags=["health"])
def ready():
    """检查数据库、平台注册表与内置 Solver 的就绪状态，免认证访问。"""
    return service.readiness()
