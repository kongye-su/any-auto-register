from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from api.account_checks import AcceptedTaskResponse
from api.accounts import _require_account
from api.schemas import ErrorDetail
from app.platforms.actions import ActionsService
from app.tasks.task_commands import TaskCommandsService

router = APIRouter(tags=["actions"])
service = ActionsService()


class ActionRequest(BaseModel):
    params: dict[str, Any] = Field(default_factory=dict)


class ActionParameterResponse(BaseModel):
    key: str
    label: str
    type: str
    options: list[str]


class PlatformActionResponse(BaseModel):
    id: str
    label: str
    sync: bool
    params: list[ActionParameterResponse]


class PlatformActionsResponse(BaseModel):
    actions: list[PlatformActionResponse]


@router.get(
    "/platforms/{platform}/actions", response_model=PlatformActionsResponse, summary="List platform actions",
    responses={404: {"model": ErrorDetail}},
)
def list_actions(platform: str):
    try:
        return service.list_actions(platform)
    except KeyError as exc:
        raise HTTPException(404, f"Unknown platform: {platform}") from exc


@router.get(
    "/platforms/{platform}/capabilities", response_model=list[str], summary="List platform capabilities",
    responses={404: {"model": ErrorDetail}},
)
def list_capabilities(platform: str):
    try:
        return service.list_capabilities(platform)
    except KeyError as exc:
        raise HTTPException(404, f"Unknown platform: {platform}") from exc


@router.post(
    "/accounts/{account_id:int}/actions/{action_id}", status_code=202, response_model=AcceptedTaskResponse,
    summary="Queue an account action", responses={404: {"model": ErrorDetail}},
)
def execute_action(account_id: int, action_id: str, body: ActionRequest):
    account = _require_account(account_id)
    return TaskCommandsService().create_platform_action_task(
        {"platform": account["platform"], "account_id": account_id, "action_id": action_id, "params": body.params}
    )
