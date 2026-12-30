from __future__ import annotations

from application.task_handlers.account_check import execute_account_check_task
from application.task_handlers.oauth import execute_oauth_task
from application.task_handlers.platform_action import execute_platform_action_task
from application.task_handlers.register import execute_register_task
from application.task_logger import TaskLogger
from core.schemas import (
    TASK_STATUS_FAILED,
    TASK_TYPE_ACCOUNT_CHECK,
    TASK_TYPE_OAUTH,
    TASK_TYPE_PLATFORM_ACTION,
    TASK_TYPE_REGISTER,
)
from infrastructure.tasks_repository import TasksRepository

_HANDLERS = {
    TASK_TYPE_REGISTER: execute_register_task,
    TASK_TYPE_ACCOUNT_CHECK: execute_account_check_task,
    TASK_TYPE_PLATFORM_ACTION: execute_platform_action_task,
    TASK_TYPE_OAUTH: execute_oauth_task,
}


class TaskExecutionService:
    def __init__(self, repository: TasksRepository | None = None):
        self.repository = repository or TasksRepository()

    def recover_interrupted_tasks(self) -> None:
        self.repository.mark_incomplete_tasks_interrupted()

    def claim_next_task(
        self, *, running_platform_counts: dict[str, int], busy_account_keys: set[str],
        max_parallel_per_platform: int,
    ) -> dict | None:
        return self.repository.claim_next_runnable_task(
            running_platform_counts=running_platform_counts,
            busy_account_keys=busy_account_keys,
            max_parallel_per_platform=max_parallel_per_platform,
        )

    def execute_task(self, task_id: str) -> None:
        task = self.repository.start_task(task_id)
        if task is None:
            return
        task_type, platform, payload = task
        logger = TaskLogger(task_id, self.repository)
        handler = _HANDLERS.get(task_type)
        if handler is None:
            logger.finish(TASK_STATUS_FAILED, error=f"未知任务类型: {task_type}")
            return
        try:
            handler(platform, payload, logger)
        except Exception as exc:
            logger.log(str(exc), level="error")
            logger.finish(TASK_STATUS_FAILED, error=str(exc))
