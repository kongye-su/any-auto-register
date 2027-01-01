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
    ids: list[str] = Field(default_factory=list, description="待删除的任务 ID 列表（留空表示按平台/状态条件清空）")
    platform: str = Field(default="", description="按平台过滤删除")
    status: str = Field(default="", description="按状态过滤删除")


class RegisterTaskRequest(BaseModel):
    platform: str = Field(description="注册目标平台标识")
    email: Optional[str] = Field(default=None, description="指定注册邮箱（留空则自动分配临时邮箱）")
    password: Optional[str] = Field(default=None, description="指定密码（留空则自动生成）")
    count: int = Field(default=1, description="计划注册账号数量")
    concurrency: int = Field(default=1, description="并发执行数")
    proxy: Optional[str] = Field(default=None, description="指定代理地址（留空则按配置自动获取）")
    executor_type: str = Field(default="protocol", description="执行器类型（如 protocol、browser）")
    captcha_solver: str = Field(default="auto", description="验证码求解策略")
    extra: dict = Field(default_factory=dict, description="平台附加注册参数")


class CommandTaskResponse(TaskResponse):
    terminal: bool = Field(description="是否已进入终态")
    cancellable: bool = Field(description="是否允许取消")


class TaskDeleteResponse(DeletedCountResponse):
    ids: list[str] = Field(description="本次删除命中的任务 ID 列表")
    select_all: bool = Field(description="是否为全选/按条件批量清空模式")


@router.post("", status_code=201, response_model=CommandTaskResponse, summary="创建账号注册任务")
def create_register_task(body: RegisterTaskRequest):
    return command_service.create_register_task(body.model_dump())


@router.post("/{task_id}/cancellations", response_model=CommandTaskResponse, responses={404: {"model": ErrorDetail}}, summary="取消运行中的任务")
def cancel_task(task_id: str):
    task = command_service.cancel_task(task_id)
    if not task:
        raise HTTPException(404, "任务不存在")
    return task


@router.delete("/{task_id}", response_model=TaskDeleteResponse, responses={404: {"model": ErrorDetail}}, summary="删除单个任务记录")
def delete_task(task_id: str):
    result = command_service.delete_tasks([task_id])
    if not result["deleted"]:
        raise HTTPException(404, "任务不存在")
    return result


@router.delete("", response_model=TaskDeleteResponse, summary="批量删除或清空任务记录")
def delete_tasks(body: DeleteTasksRequest):
    # Empty ids means delete all tasks (optionally limited by platform/status filters).
    ids = [str(item).strip() for item in (body.ids or []) if str(item or "").strip()]
    return command_service.delete_tasks(
        ids,
        platform=str(body.platform or ""),
        status=str(body.status or ""),
    )


@router.get("/{task_id}/events/stream", response_class=StreamingResponse, responses={200: {"description": "SSE 实时事件流（text/event-stream）", "content": {"text/event-stream": {"schema": {"type": "string"}}}}, 404: {"model": ErrorDetail}}, summary="订阅任务实时事件流（SSE）")
async def stream_logs(task_id: str, since: int = 0):
    if not query_service.get_task(task_id):
        raise HTTPException(404, "任务不存在")
    return StreamingResponse(
        command_service.stream_task_events(task_id, since=since),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
