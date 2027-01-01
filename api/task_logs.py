from __future__ import annotations

from pydantic import BaseModel, Field
from typing import Any

from fastapi import APIRouter

from app.tasks.task_logs import TaskLogsService

router = APIRouter(prefix="/task-logs", tags=["task-logs"])
service = TaskLogsService()


class TaskLogItemResponse(BaseModel):
    id: int = Field(description="日志记录 ID")
    platform: str = Field(description="所属平台")
    email: str | None = Field(description="涉及的账号邮箱")
    status: str = Field(description="执行结果状态")
    error: str | None = Field(description="失败时的错误信息")
    detail: dict[str, Any] = Field(description="结构化日志明细")
    created_at: str | None = Field(description="记录时间")


class TaskLogsResponse(BaseModel):
    total: int = Field(description="总日志条数")
    page: int = Field(description="当前页码")
    items: list[TaskLogItemResponse] = Field(description="日志记录列表")


@router.get("", response_model=TaskLogsResponse, summary="分页查询历史注册任务日志")
def list_task_logs(platform: str = "", page: int = 1, page_size: int = 50):
    return service.list_logs(platform=platform, page=page, page_size=page_size)
