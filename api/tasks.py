from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from api.schemas import ErrorDetail

from app.tasks.tasks_query import TasksQueryService

router = APIRouter(prefix="/tasks", tags=["tasks"])
service = TasksQueryService()


class TaskProgressResponse(BaseModel):
    current: int
    total: int


class TaskResponse(BaseModel):
    task_id: str
    type: str
    platform: str
    status: str
    progress_detail: TaskProgressResponse
    success: int
    error_count: int
    error: str | None
    created_at: str | None
    started_at: str | None
    finished_at: str | None
    result: dict[str, Any] | None


class TaskListResponse(BaseModel):
    total: int
    page: int
    items: list[TaskResponse]


class TaskEventResponse(BaseModel):
    id: int
    task_id: str
    type: str
    level: str
    message: str
    line: str
    detail: dict[str, Any]
    created_at: str | None


class TaskEventsResponse(BaseModel):
    items: list[TaskEventResponse]
    has_more: bool


@router.get("", response_model=TaskListResponse, summary="List tasks")
def list_tasks(platform: str = "", status: str = "", page: int = 1, page_size: int = 50):
    return service.list_tasks(platform=platform, status=status, page=page, page_size=page_size)


@router.get("/{task_id}", response_model=TaskResponse, responses={404: {"model": ErrorDetail}}, summary="Get task")
def get_task(task_id: str):
    task = service.get_task(task_id)
    if not task:
        raise HTTPException(404, "任务不存在")
    return task


@router.get("/{task_id}/events", response_model=TaskEventsResponse, responses={404: {"model": ErrorDetail}}, summary="List task events")
def list_task_events(task_id: str, since: int = 0, before: int | None = None, limit: int = 200):
    task = service.get_task(task_id)
    if not task:
        raise HTTPException(404, "任务不存在")
    return service.list_events(task_id, since=since, before=before, limit=limit)
