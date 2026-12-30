from __future__ import annotations

from typing import Any

from infrastructure.tasks_repository import TasksRepository


class TaskLogger:
    def __init__(self, task_id: str, repository: TasksRepository):
        self.task_id = task_id
        self.repository = repository

    def log(self, message: str, *, level: str = "info", event_type: str = "log", detail: dict | None = None) -> None:
        self.repository.append_task_event(self.task_id, message, event_type=event_type, level=level, detail=detail)
        print(f"[task:{self.task_id}] {message}")

    def is_cancel_requested(self) -> bool:
        return self.repository.is_cancel_requested(self.task_id)

    def set_progress(self, current: int, total: int | None = None) -> None:
        self.repository.set_progress(self.task_id, current, total)

    def record_success(self) -> None:
        self.repository.record_success(self.task_id)

    def record_error(self, error: str) -> None:
        self.repository.record_error(self.task_id, error)

    def add_cashier_url(self, url: str) -> None:
        self.repository.add_cashier_url(self.task_id, url)

    def set_result_data(self, data: Any) -> None:
        self.repository.set_result_data(self.task_id, data)

    def finish(self, status: str, *, error: str = "") -> None:
        self.repository.finish_task(self.task_id, status, error=error)
