from __future__ import annotations

from pydantic import BaseModel
from typing import Any

from fastapi import APIRouter

from app.tasks.task_logs import TaskLogsService

router = APIRouter(prefix="/task-logs", tags=["task-logs"])
service = TaskLogsService()


class TaskLogItemResponse(BaseModel):
    id: int
    platform: str
    email: str | None
    status: str
    error: str | None
    detail: dict[str, Any]
    created_at: str | None


class TaskLogsResponse(BaseModel):
    total: int
    page: int
    items: list[TaskLogItemResponse]


@router.get("", response_model=TaskLogsResponse, summary="List registration task logs")
def list_task_logs(platform: str = "", page: int = 1, page_size: int = 50):
    return service.list_logs(platform=platform, page=page, page_size=page_size)
