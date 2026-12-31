from __future__ import annotations

from fastapi import APIRouter
from pydantic import BaseModel

from app.system.health import HealthService

router = APIRouter(tags=["health"])
service = HealthService()


class HealthResponse(BaseModel):
    ok: bool
    service: str


class ReadinessCheckResponse(BaseModel):
    ok: bool
    error: str


class RegistryReadinessResponse(ReadinessCheckResponse):
    platform_count: int


class SolverReadinessResponse(BaseModel):
    running: bool


class ReadinessResponse(BaseModel):
    ok: bool
    database: ReadinessCheckResponse
    registry: RegistryReadinessResponse
    solver: SolverReadinessResponse


@router.get("/health", response_model=HealthResponse, summary="Check service health", tags=["health"])
def health():
    return service.health()


@router.get("/ready", response_model=ReadinessResponse, summary="Check service readiness", tags=["health"])
def ready():
    return service.readiness()
