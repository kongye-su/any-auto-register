from fastapi import APIRouter
from pydantic import BaseModel, StrictBool

from app.system.system import SystemService

router = APIRouter(prefix="/system", tags=["system"])
service = SystemService()


class SolverSettingsRequest(BaseModel):
    autostart: StrictBool


class SolverStatusResponse(BaseModel):
    running: bool
    autostart: bool


class SolverSettingsResponse(BaseModel):
    autostart: bool


class SolverRestartResponse(BaseModel):
    message: str


class ReleaseResponse(BaseModel):
    tag: str
    name: str
    html_url: str
    body: str
    published_at: str


class VersionResponse(BaseModel):
    current: str
    latest: ReleaseResponse | None
    has_update: bool


@router.patch("/solver", response_model=SolverSettingsResponse, summary="Update solver settings", tags=["system"])
def update_solver_settings(body: SolverSettingsRequest):
    return service.set_solver_autostart(body.autostart)


@router.get("/solver", response_model=SolverStatusResponse, summary="Get solver status", tags=["system"])
def solver_status():
    return service.solver_status()


@router.post("/solver/restarts", response_model=SolverRestartResponse, summary="Restart solver", tags=["system"])
def solver_restart():
    return service.restart_solver()


@router.get("/version", response_model=VersionResponse, summary="Get application version", tags=["system"])
def get_version():
    return service.get_version()
