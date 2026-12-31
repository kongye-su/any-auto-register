from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from api.schemas import DeletedCountResponse, ErrorDetail
from api.tasks import TaskResponse

from app.tasks.task_commands import TaskCommandsService
from app.tasks.tasks_query import TasksQueryService

router = APIRouter(prefix="/tasks", tags=["task-commands"])
command_service = TaskCommandsService()
query_service = TasksQueryService()


class DeleteTasksRequest(BaseModel):
    ids: list[str] = Field(default_factory=list)
    platform: str = ""
    status: str = ""


class RegisterTaskRequest(BaseModel):
    platform: str
    email: Optional[str] = None
    password: Optional[str] = None
    count: int = 1
    concurrency: int = 1
    proxy: Optional[str] = None
    executor_type: str = "protocol"
    captcha_solver: str = "auto"
    extra: dict = Field(default_factory=dict)


class CommandTaskResponse(TaskResponse):
    terminal: bool
    cancellable: bool


class TaskDeleteResponse(DeletedCountResponse):
    ids: list[str]
    select_all: bool


@router.post("", status_code=201, response_model=CommandTaskResponse, summary="Create registration task")
def create_register_task(body: RegisterTaskRequest):
    return command_service.create_register_task(body.model_dump())


@router.post("/{task_id}/cancellations", response_model=CommandTaskResponse, responses={404: {"model": ErrorDetail}}, summary="Cancel task")
def cancel_task(task_id: str):
    task = command_service.cancel_task(task_id)
    if not task:
        raise HTTPException(404, "任务不存在")
    return task


@router.delete("/{task_id}", response_model=TaskDeleteResponse, responses={404: {"model": ErrorDetail}}, summary="Delete task")
def delete_task(task_id: str):
    result = command_service.delete_tasks([task_id])
    if not result["deleted"]:
        raise HTTPException(404, "任务不存在")
    return result


@router.delete("", response_model=TaskDeleteResponse, summary="Delete tasks")
def delete_tasks(body: DeleteTasksRequest):
    # Empty ids means delete all tasks (optionally limited by platform/status filters).
    ids = [str(item).strip() for item in (body.ids or []) if str(item or "").strip()]
    return command_service.delete_tasks(
        ids,
        platform=str(body.platform or ""),
        status=str(body.status or ""),
    )


@router.get("/{task_id}/events/stream", response_class=StreamingResponse, responses={200: {"content": {"text/event-stream": {"schema": {"type": "string"}}}}, 404: {"model": ErrorDetail}}, summary="Stream task events")
async def stream_logs(task_id: str, since: int = 0):
    if not query_service.get_task(task_id):
        raise HTTPException(404, "任务不存在")
    return StreamingResponse(
        command_service.stream_task_events(task_id, since=since),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
