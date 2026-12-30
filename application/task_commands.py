from __future__ import annotations

import asyncio
import json
from typing import Any, AsyncIterator

from application.tasks_query import TasksQueryService, serialize_task
from core.schemas import (
    ACTIVE_TASK_STATUSES,
    TASK_STATUS_CANCELLED,
    TASK_STATUS_FAILED,
    TASK_STATUS_INTERRUPTED,
    TASK_STATUS_PENDING,
    TASK_TYPE_ACCOUNT_CHECK,
    TASK_TYPE_OAUTH,
    TASK_TYPE_PLATFORM_ACTION,
    TASK_TYPE_REGISTER,
    TERMINAL_TASK_STATUSES,
    TaskSummary,
)
from infrastructure.tasks_read_repository import TasksReadRepository, task_summary
from infrastructure.tasks_repository import TasksRepository


class TaskCommandsService:
    def __init__(self, repository: TasksRepository | None = None):
        self.repository = repository or TasksRepository()
        self.query = TasksQueryService(TasksReadRepository(self.repository))

    @staticmethod
    def _serialize_command(task: TaskSummary) -> dict:
        return {
            **serialize_task(task),
            "terminal": task.status in TERMINAL_TASK_STATUSES,
            "cancellable": task.status in ACTIVE_TASK_STATUSES or task.status == TASK_STATUS_PENDING,
        }

    def create_register_task(self, payload: dict[str, Any]) -> dict[str, Any]:
        count = max(int(payload.get("count", 1) or 1), 1)
        task = self.repository.create_task(
            task_type=TASK_TYPE_REGISTER,
            platform=str(payload.get("platform", "")),
            payload=payload,
            progress_total=count,
        )
        return self._serialize_command(task_summary(task))

    def create_account_check_task(
        self,
        platform: str,
        account_ids: list[int],
    ) -> dict[str, Any]:
        task = self.repository.create_task(
            task_type=TASK_TYPE_ACCOUNT_CHECK,
            platform=str(platform or "").strip(),
            payload={
                "account_ids": account_ids,
            },
            progress_total=len(account_ids),
        )
        return self._serialize_command(task_summary(task))

    def create_platform_action_task(self, payload: dict[str, Any]) -> dict[str, Any]:
        task = self.repository.create_task(
            task_type=TASK_TYPE_PLATFORM_ACTION,
            platform=str(payload.get("platform", "")),
            payload=payload,
            progress_total=1,
        )
        return self._serialize_command(task_summary(task))

    def create_oauth_task(
        self,
        platform: str,
        account_ids: list[int],
        mode: str,
        *,
        concurrency: int = 1,
        use_proxy: bool = False,
    ) -> dict[str, Any]:
        platform = str(platform or "").strip()
        normalized_ids = [int(account_id) for account_id in account_ids]
        normalized_concurrency = min(max(int(concurrency or 1), 1), 5)
        task = self.repository.create_task(
            task_type=TASK_TYPE_OAUTH,
            platform=platform,
            payload={
                "account_ids": normalized_ids,
                "mode": mode,
                "concurrency": normalized_concurrency,
                "use_proxy": bool(use_proxy),
            },
            progress_total=len(normalized_ids),
            result_seed={
                "data": {"authorized": 0, "refreshed": 0, "skipped": 0, "failed": 0}
            },
        )
        return self._serialize_command(task_summary(task))

    def cancel_task(self, task_id: str) -> dict | None:
        task = self.repository.request_cancel(task_id)
        return self._serialize_command(task_summary(task)) if task else None

    def delete_tasks(
        self, task_ids: list[str] | None = None, *, platform: str = "", status: str = "",
    ) -> dict:
        return self.repository.delete_tasks(task_ids, platform=platform, status=status)

    async def stream_task_events(self, task_id: str, *, since: int = 0) -> AsyncIterator[str]:
        cursor = since
        heartbeat_interval = 10.0
        loop = asyncio.get_running_loop()
        last_stream_activity = loop.time()

        yield "retry: 5000\n"
        yield ": connected\n\n"

        while True:
            emitted = False
            items = self.query.list_events(task_id, since=cursor, limit=200)["items"]
            for item in items:
                cursor = max(cursor, int(item["id"] or 0))
                yield f"data: {json.dumps(item, ensure_ascii=False)}\n\n"
                emitted = True

            current = self.query.get_task(task_id)
            if not current:
                yield f"data: {json.dumps({'done': True, 'status': TASK_STATUS_FAILED, 'line': '任务不存在'}, ensure_ascii=False)}\n\n"
                break
            if current["status"] in TERMINAL_TASK_STATUSES:
                if self.query.list_events(task_id, since=cursor, limit=1)["items"]:
                    await asyncio.sleep(0)
                    continue
                if current["status"] == TASK_STATUS_INTERRUPTED:
                    line = "任务已中断"
                elif current["status"] == TASK_STATUS_CANCELLED:
                    line = "任务已取消"
                elif current["status"] == TASK_STATUS_FAILED:
                    line = current.get("error") or "任务失败"
                else:
                    line = "任务已完成"
                yield f"data: {json.dumps({'done': True, 'status': current['status'], 'line': line}, ensure_ascii=False)}\n\n"
                break
            if emitted:
                last_stream_activity = loop.time()
            elif loop.time() - last_stream_activity >= heartbeat_interval:
                yield ": ping\n\n"
                last_stream_activity = loop.time()
            await asyncio.sleep(0.5)
