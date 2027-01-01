from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from api.schemas import ErrorDetail
from app.accounts.account_checks import AccountChecksService

router = APIRouter(prefix="/accounts", tags=["account-checks"])
service = AccountChecksService()


class CheckAccountsRequest(BaseModel):
    platform: str = Field(description="待检测账号所属平台")
    ids: list[int] = Field(default_factory=list, description="待检测账号 ID 列表（留空表示按平台检测）")


class TaskProgressResponse(BaseModel):
    current: int = Field(description="已完成进度数")
    total: int = Field(description="总任务条目数")


class AcceptedTaskResponse(BaseModel):
    task_id: str = Field(description="后台任务 ID")
    type: str = Field(description="任务类型")
    platform: str = Field(description="所属平台")
    status: str = Field(description="当前任务状态（pending/running/completed/failed/cancelled）")
    progress_detail: TaskProgressResponse = Field(description="执行进度明细")
    success: int = Field(description="成功数")
    error_count: int = Field(description="失败数")
    error: str = Field(description="任务级错误信息")
    created_at: str | None = Field(description="创建时间")
    started_at: str | None = Field(description="开始执行时间")
    finished_at: str | None = Field(description="完成时间")
    result: dict[str, Any] = Field(description="任务汇总结果")
    terminal: bool = Field(description="是否已进入终态")
    cancellable: bool = Field(description="当前是否允许取消")


@router.post(
    "/checks", status_code=202, response_model=AcceptedTaskResponse, summary="提交账号有效性异步检测任务",
    responses={400: {"model": ErrorDetail}},
)
def check_accounts(body: CheckAccountsRequest):
    try:
        return service.check_async(body.platform, body.ids)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
