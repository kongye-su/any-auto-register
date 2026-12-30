from fastapi import APIRouter
from pydantic import BaseModel, StrictBool

from application.system import SystemService

router = APIRouter(tags=["system"])
service = SystemService()


class SolverSettingsRequest(BaseModel):
    autostart: StrictBool


@router.patch("/solver/settings")
def update_solver_settings(body: SolverSettingsRequest):
    return service.set_solver_autostart(body.autostart)


@router.get("/solver/status")
def solver_status():
    return service.solver_status()


@router.post("/solver/restart")
def solver_restart():
    return service.restart_solver()


@router.get("/version")
def get_version():
    return service.get_version()
