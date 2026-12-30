from __future__ import annotations

import json
import threading
import time
import uuid
from collections.abc import Callable
from datetime import datetime, timezone
from typing import Any

from sqlmodel import Session, func, select

from core.datetime_utils import serialize_datetime
from db.database import TaskEventModel, TaskModel, engine
from core.schemas import (
    ACTIVE_TASK_STATUSES,
    TASK_STATUS_CANCEL_REQUESTED,
    TASK_STATUS_CANCELLED,
    TASK_STATUS_CLAIMED,
    TASK_STATUS_FAILED,
    TASK_STATUS_INTERRUPTED,
    TASK_STATUS_PENDING,
    TASK_STATUS_RUNNING,
    TASK_TYPE_ACCOUNT_CHECK,
    TASK_TYPE_OAUTH,
    TASK_TYPE_PLATFORM_ACTION,
    TERMINAL_TASK_STATUSES,
)

_OPEN_STATUSES = ACTIVE_TASK_STATUSES | {TASK_STATUS_PENDING}
# The task runtime runs in one process. Serialize read-modify-write transactions across its threads.
_write_lock = threading.Lock()


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _json_default(value: Any) -> Any:
    if isinstance(value, datetime):
        return serialize_datetime(value)
    raise TypeError(f"Object of type {type(value).__name__} is not JSON serializable")


def _dump_json(data: Any) -> str:
    return json.dumps(data, ensure_ascii=False, default=_json_default)


def _task_account_keys(task_type: str, payload: dict) -> list[str]:
    if task_type in {TASK_TYPE_ACCOUNT_CHECK, TASK_TYPE_OAUTH}:
        ids = {int(value) for value in payload.get("account_ids", []) if int(value or 0) > 0}
        return [f"account:{account_id}" for account_id in sorted(ids)]
    if task_type == TASK_TYPE_PLATFORM_ACTION:
        account_id = int(payload.get("account_id", 0) or 0)
        if account_id > 0:
            return [f"account:{account_id}"]
    return []


def _add_event(
    session: Session, task_id: str, message: str, *, event_type: str = "log",
    level: str = "info", detail: dict | None = None,
) -> TaskEventModel:
    event = TaskEventModel(
        task_id=task_id, message=message, type=event_type, level=level,
        detail_json=_dump_json(detail or {}),
    )
    session.add(event)
    return event


class TasksRepository:
    def create_task(
        self, *, task_type: str, platform: str, payload: dict,
        progress_total: int = 1, result_seed: dict | None = None,
    ) -> TaskModel:
        task_id = f"task_{int(time.time() * 1000)}_{uuid.uuid4().hex[:6]}"
        task = TaskModel(
            id=task_id, type=task_type, platform=platform.strip(), status=TASK_STATUS_PENDING,
            payload_json=_dump_json({key: value for key, value in payload.items() if key != "platform"}),
            result_json=_dump_json({"errors": [], "cashier_urls": [], "data": None, **(result_seed or {})}),
            progress_total=max(int(progress_total or 0), 0),
        )
        with _write_lock, Session(engine, expire_on_commit=False) as session:
            session.add(task)
            session.flush()
            _add_event(session, task_id, f"任务已创建: {task_type}", event_type="state")
            session.commit()
        return task

    def get_task(self, task_id: str) -> TaskModel | None:
        with Session(engine) as session:
            return session.get(TaskModel, task_id)

    def list_tasks(
        self, *, platform: str = "", status: str = "", page: int = 1, page_size: int = 50,
    ) -> tuple[int, list[TaskModel]]:
        page = max(page, 1)
        page_size = min(max(page_size, 1), 200)
        query = select(TaskModel)
        count = select(func.count()).select_from(TaskModel)
        if platform:
            query = query.where(TaskModel.platform == platform)
            count = count.where(TaskModel.platform == platform)
        if status:
            query = query.where(TaskModel.status == status)
            count = count.where(TaskModel.status == status)
        query = query.order_by(TaskModel.created_at.desc()).offset((page - 1) * page_size).limit(page_size)
        with Session(engine) as session:
            return session.exec(count).one(), list(session.exec(query).all())

    def list_task_events(
        self, task_id: str, *, since: int = 0, before: int | None = None, limit: int = 200,
    ) -> list[TaskEventModel]:
        limit = min(max(int(limit or 0), 1), 500)
        since = max(int(since or 0), 0)
        query = select(TaskEventModel).where(TaskEventModel.task_id == task_id, TaskEventModel.id > since)
        with Session(engine) as session:
            if before is None:
                return list(session.exec(query.order_by(TaskEventModel.id).limit(limit)).all())
            if before > 0:
                query = query.where(TaskEventModel.id < before)
            rows = session.exec(query.order_by(TaskEventModel.id.desc()).limit(limit)).all()
            return list(reversed(rows))

    def append_task_event(
        self, task_id: str, message: str, *, event_type: str = "log",
        level: str = "info", detail: dict | None = None,
    ) -> TaskEventModel | None:
        with _write_lock, Session(engine, expire_on_commit=False) as session:
            if session.get(TaskModel, task_id) is None:
                return None
            event = _add_event(session, task_id, message, event_type=event_type, level=level, detail=detail)
            session.commit()
            return event

    def mark_incomplete_tasks_interrupted(self) -> None:
        with _write_lock, Session(engine) as session:
            tasks = session.exec(select(TaskModel).where(TaskModel.status.in_(_OPEN_STATUSES))).all()
            for task in tasks:
                task.status = TASK_STATUS_INTERRUPTED
                task.error = task.error or "任务在服务重启后被中断"
                task.finished_at = _utcnow()
                _add_event(session, task.id, "任务在服务重启后被标记为中断", event_type="state", level="warning")
            session.commit()

    def delete_tasks(
        self, task_ids: list[str] | None = None, *, platform: str = "", status: str = "",
    ) -> dict:
        unique_ids = list(dict.fromkeys(str(item).strip() for item in (task_ids or []) if str(item or "").strip()))
        platform = str(platform or "").strip()
        status = str(status or "").strip()
        deleted_ids = []
        with _write_lock, Session(engine) as session:
            if unique_ids:
                tasks = [task for task_id in unique_ids if (task := session.get(TaskModel, task_id)) is not None]
            else:
                query = select(TaskModel)
                if platform:
                    query = query.where(TaskModel.platform == platform)
                if status:
                    query = query.where(TaskModel.status == status)
                tasks = session.exec(query).all()
            for task in tasks:
                events = session.exec(select(TaskEventModel).where(TaskEventModel.task_id == task.id)).all()
                for event in events:
                    session.delete(event)
                session.delete(task)
                deleted_ids.append(task.id)
            session.commit()
        return {
            "deleted": len(deleted_ids), "ids": deleted_ids, "select_all": not unique_ids,
            "platform": platform or None, "status": status or None,
        }

    def request_cancel(self, task_id: str) -> TaskModel | None:
        with _write_lock, Session(engine, expire_on_commit=False) as session:
            task = session.get(TaskModel, task_id)
            if task is None or task.status in TERMINAL_TASK_STATUSES:
                return task
            if task.status == TASK_STATUS_PENDING:
                task.status = TASK_STATUS_CANCELLED
                task.finished_at = _utcnow()
                task.error = task.error or "任务在开始前被取消"
            else:
                task.status = TASK_STATUS_CANCEL_REQUESTED
            _add_event(session, task_id, "已请求取消任务", event_type="state", level="warning")
            session.commit()
            return task

    def claim_next_runnable_task(
        self, *, running_platform_counts: dict[str, int], busy_account_keys: set[str],
        max_parallel_per_platform: int,
    ) -> dict | None:
        with _write_lock, Session(engine, expire_on_commit=False) as session:
            tasks = session.exec(
                select(TaskModel).where(TaskModel.status == TASK_STATUS_PENDING).order_by(TaskModel.created_at)
            ).all()
            for task in tasks:
                if task.platform and running_platform_counts.get(task.platform, 0) >= max_parallel_per_platform:
                    continue
                account_keys = _task_account_keys(task.type, task.get_payload())
                if busy_account_keys.intersection(account_keys):
                    continue
                task.status = TASK_STATUS_CLAIMED
                task.started_at = task.started_at or _utcnow()
                session.commit()
                return {"id": task.id, "platform": task.platform, "account_keys": account_keys}
        return None

    def start_task(self, task_id: str) -> tuple[str, str, dict] | None:
        with _write_lock, Session(engine) as session:
            task = session.get(TaskModel, task_id)
            if task is None or task.status not in {TASK_STATUS_PENDING, TASK_STATUS_CLAIMED, TASK_STATUS_CANCEL_REQUESTED}:
                return None
            if task.status == TASK_STATUS_CANCEL_REQUESTED:
                task.status = TASK_STATUS_CANCELLED
                task.finished_at = _utcnow()
                task.error = "任务在启动后立即被取消"
                _add_event(session, task_id, f"任务结束: {task.status}", event_type="state", level="warning",
                           detail={"status": task.status, "error": task.error})
                session.commit()
                return None
            task.status = TASK_STATUS_RUNNING
            task.started_at = task.started_at or _utcnow()
            task_input = task.type, task.platform, task.get_payload()
            _add_event(session, task_id, "任务已开始执行", event_type="state")
            session.commit()
            return task_input

    def is_cancel_requested(self, task_id: str) -> bool:
        task = self.get_task(task_id)
        return task is None or task.status in {TASK_STATUS_CANCEL_REQUESTED, TASK_STATUS_CANCELLED}

    def _update(self, task_id: str, mutate: Callable[[TaskModel], None]) -> None:
        with _write_lock, Session(engine) as session:
            task = session.get(TaskModel, task_id)
            if task is not None and task.status not in TERMINAL_TASK_STATUSES:
                mutate(task)
                session.commit()

    def set_progress(self, task_id: str, current: int, total: int | None = None) -> None:
        def update(task: TaskModel) -> None:
            task.progress_current = max(int(current), 0)
            if total is not None:
                task.progress_total = max(int(total), 0)

        self._update(task_id, update)

    def record_success(self, task_id: str) -> None:
        def update(task: TaskModel) -> None:
            task.success_count += 1

        self._update(task_id, update)

    def record_error(self, task_id: str, error: str) -> None:
        def update(task: TaskModel) -> None:
            task.error_count += 1
            result = task.get_result()
            result.setdefault("errors", []).append(error)
            task.set_result(result)

        self._update(task_id, update)

    def add_cashier_url(self, task_id: str, url: str) -> None:
        def update(task: TaskModel) -> None:
            result = task.get_result()
            result.setdefault("cashier_urls", []).append(url)
            task.set_result(result)

        self._update(task_id, update)

    def set_result_data(self, task_id: str, data: Any) -> None:
        def update(task: TaskModel) -> None:
            task.set_result({**task.get_result(), "data": data})

        self._update(task_id, update)

    def finish_task(self, task_id: str, status: str, *, error: str = "") -> None:
        with _write_lock, Session(engine) as session:
            task = session.get(TaskModel, task_id)
            if task is None or task.status in TERMINAL_TASK_STATUSES:
                return
            if task.status == TASK_STATUS_CANCEL_REQUESTED and status != TASK_STATUS_CANCELLED:
                status, error = TASK_STATUS_CANCELLED, "任务已取消"
            task.status = status
            task.finished_at = _utcnow()
            if error:
                task.error = error
            level = "info"
            if status == TASK_STATUS_FAILED:
                level = "error"
            elif status in {TASK_STATUS_CANCELLED, TASK_STATUS_INTERRUPTED}:
                level = "warning"
            _add_event(session, task_id, f"任务结束: {status}", event_type="state", level=level,
                       detail={"status": status, "error": error})
            session.commit()

    def active_oauth_account_ids(self, platform: str, mode: str) -> set[int]:
        account_ids: set[int] = set()
        with Session(engine) as session:
            tasks = session.exec(select(TaskModel).where(
                TaskModel.type == TASK_TYPE_OAUTH,
                TaskModel.platform == platform,
                TaskModel.status.in_(_OPEN_STATUSES),
            )).all()
            for task in tasks:
                try:
                    payload = task.get_payload()
                except ValueError:
                    continue
                if not isinstance(payload, dict) or payload.get("mode") != mode:
                    continue
                ids = payload.get("account_ids")
                if not isinstance(ids, list):
                    continue
                for value in ids:
                    try:
                        account_id = int(value)
                    except (TypeError, ValueError, OverflowError):
                        continue
                    if account_id > 0:
                        account_ids.add(account_id)
        return account_ids
