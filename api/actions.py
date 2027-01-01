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
    params: dict[str, Any] = Field(default_factory=dict, description="动作执行参数键值对")


class ActionParameterResponse(BaseModel):
    key: str = Field(description="参数键名")
    label: str = Field(description="参数展示标签")
    type: str = Field(description="参数输入控件类型")
    options: list[str] = Field(description="可选值列表")


class PlatformActionResponse(BaseModel):
    id: str = Field(description="动作唯一标识")
    label: str = Field(description="动作展示名称")
    sync: bool = Field(description="是否为同步动作")
    params: list[ActionParameterResponse] = Field(description="动作参数定义列表")


class PlatformActionsResponse(BaseModel):
    actions: list[PlatformActionResponse] = Field(description="平台支持的动作列表")


@router.get(
    "/platforms/{platform}/actions", response_model=PlatformActionsResponse, summary="获取平台可用扩展动作列表",
    responses={404: {"model": ErrorDetail}},
)
def list_actions(platform: str):
    try:
        return service.list_actions(platform)
    except KeyError as exc:
        raise HTTPException(404, f"Unknown platform: {platform}") from exc


@router.get(
    "/platforms/{platform}/capabilities", response_model=list[str], summary="获取平台支持的能力标识列表",
    responses={404: {"model": ErrorDetail}},
)
def list_capabilities(platform: str):
    try:
        return service.list_capabilities(platform)
    except KeyError as exc:
        raise HTTPException(404, f"Unknown platform: {platform}") from exc


@router.post(
    "/accounts/{account_id:int}/actions/{action_id}", status_code=202, response_model=AcceptedTaskResponse,
    summary="为指定账号提交平台扩展动作任务", responses={404: {"model": ErrorDetail}},
)
def execute_action(account_id: int, action_id: str, body: ActionRequest):
    account = _require_account(account_id)
    return TaskCommandsService().create_platform_action_task(
        {"platform": account["platform"], "account_id": account_id, "action_id": action_id, "params": body.params}
    )
