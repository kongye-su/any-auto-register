from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from api.schemas import ErrorDetail

from app.tasks.tasks_query import TasksQueryService

router = APIRouter(prefix="/tasks", tags=["tasks"])
service = TasksQueryService()


class TaskProgressResponse(BaseModel):
    current: int = Field(description="已完成数")
    total: int = Field(description="总数")


class TaskResponse(BaseModel):
    task_id: str = Field(description="任务唯一 ID")
    type: str = Field(description="任务类型（register/check/action/oauth 等）")
    platform: str = Field(description="所属平台")
    status: str = Field(description="任务状态")
    progress_detail: TaskProgressResponse = Field(description="进度详情")
    success: int = Field(description="成功数")
    error_count: int = Field(description="失败数")
    error: str | None = Field(description="错误信息")
    created_at: str | None = Field(description="创建时间")
    started_at: str | None = Field(description="开始时间")
    finished_at: str | None = Field(description="结束时间")
    result: dict[str, Any] | None = Field(description="任务结果数据")


class TaskListResponse(BaseModel):
    total: int = Field(description="符合条件的任务总数")
    page: int = Field(description="当前页码")
    items: list[TaskResponse] = Field(description="任务列表")


class TaskEventResponse(BaseModel):
    id: int = Field(description="事件自增 ID（可用于 since/before 游标分页）")
    task_id: str = Field(description="所属任务 ID")
    type: str = Field(description="事件类型")
    level: str = Field(description="日志级别（info/warn/error 等）")
    message: str = Field(description="事件摘要消息")
    line: str = Field(description="格式化日志行")
    detail: dict[str, Any] = Field(description="结构化事件详情")
    created_at: str | None = Field(description="事件时间")


class TaskEventsResponse(BaseModel):
    items: list[TaskEventResponse] = Field(description="事件记录列表")
    has_more: bool = Field(description="是否还有更早的历史事件")


@router.get("", response_model=TaskListResponse, summary="分页查询后台任务列表")
def list_tasks(platform: str = "", status: str = "", page: int = 1, page_size: int = 50):
    return service.list_tasks(platform=platform, status=status, page=page, page_size=page_size)


@router.get("/{task_id}", response_model=TaskResponse, responses={404: {"model": ErrorDetail}}, summary="获取单个任务详情")
def get_task(task_id: str):
    task = service.get_task(task_id)
    if not task:
        raise HTTPException(404, "任务不存在")
    return task


@router.get("/{task_id}/events", response_model=TaskEventsResponse, responses={404: {"model": ErrorDetail}}, summary="分页查询任务事件日志")
def list_task_events(task_id: str, since: int = 0, before: int | None = None, limit: int = 200):
    task = service.get_task(task_id)
    if not task:
        raise HTTPException(404, "任务不存在")
    return service.list_events(task_id, since=since, before=before, limit=limit)
