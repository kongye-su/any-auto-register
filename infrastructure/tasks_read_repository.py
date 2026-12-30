from __future__ import annotations

from core.datetime_utils import format_local_clock
from core.db import TaskEventModel, TaskModel
from core.schemas import TaskEvent, TaskProgress, TaskSummary
from infrastructure.tasks_repository import TasksRepository


def task_summary(task: TaskModel) -> TaskSummary:
    return TaskSummary(
        id=task.id,
        type=task.type,
        platform=task.platform,
        status=task.status,
        progress=TaskProgress(current=task.progress_current, total=task.progress_total),
        success=task.success_count,
        error_count=task.error_count,
        error=task.error,
        created_at=task.created_at,
        started_at=task.started_at,
        finished_at=task.finished_at,
        result=task.get_result(),
    )


def _to_event(event: TaskEventModel) -> TaskEvent:
    return TaskEvent(
        id=event.id,
        task_id=event.task_id,
        type=event.type,
        level=event.level,
        message=event.message,
        line=f"[{format_local_clock(event.created_at)}] {event.message}",
        detail=event.get_detail(),
        created_at=event.created_at,
    )


class TasksReadRepository:
    def __init__(self, repository: TasksRepository | None = None):
        self.repository = repository or TasksRepository()

    def get(self, task_id: str) -> TaskSummary | None:
        task = self.repository.get_task(task_id)
        return task_summary(task) if task else None

    def list(self, *, platform: str = "", status: str = "", page: int = 1, page_size: int = 50) -> tuple[int, list[TaskSummary]]:
        total, tasks = self.repository.list_tasks(platform=platform, status=status, page=page, page_size=page_size)
        return total, [task_summary(task) for task in tasks]

    def list_events(
        self, task_id: str, *, since: int = 0, before: int | None = None, limit: int = 200,
    ) -> list[TaskEvent]:
        return [_to_event(event) for event in self.repository.list_task_events(task_id, since=since, before=before, limit=limit)]
