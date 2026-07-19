from __future__ import annotations

from collections.abc import Callable
import threading
from typing import Any

from sqlmodel import Session, select

from application.grok_oauth import GrokOAuthTaskService
from core.db import TaskModel, engine
from infrastructure.account_oauth_repository import AccountOAuthRepository

_ACTIVE_TASK_STATUSES = {"pending", "claimed", "running", "cancel_requested"}


def is_grok_protocol_registration(
    platform_name: str,
    payload: dict[str, Any],
    account: Any,
) -> bool:
    extra = dict(getattr(account, "extra", {}) or {})
    return bool(
        str(platform_name or "").strip().lower() == "grok"
        and str(payload.get("executor_type") or "").strip().lower() == "protocol"
        and str(extra.get("registration_mode") or "").strip().lower() == "protocol"
        and str(extra.get("sso") or "").strip()
        and str(extra.get("sso_rw") or "").strip()
    )


def _active_grok_authorize_account_ids() -> set[int]:
    account_ids: set[int] = set()
    with Session(engine) as session:
        tasks = session.exec(
            select(TaskModel)
            .where(TaskModel.type == "oauth")
            .where(TaskModel.platform == "grok")
            .where(TaskModel.status.in_(list(_ACTIVE_TASK_STATUSES)))
        ).all()
        for task in tasks:
            try:
                payload = task.get_payload()
            except Exception:
                continue
            if str(payload.get("mode") or "") != "authorize":
                continue
            for value in payload.get("account_ids") or []:
                try:
                    account_id = int(value)
                except (TypeError, ValueError):
                    continue
                if account_id > 0:
                    account_ids.add(account_id)
    return account_ids


class GrokProtocolFollowupCollector:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._account_ids: list[int] = []
        self._use_proxy = False

    def record(
        self,
        *,
        platform_name: str,
        payload: dict[str, Any],
        account: Any,
        account_id: int,
        resolved_proxy: str | None,
    ) -> bool:
        if not is_grok_protocol_registration(platform_name, payload, account):
            return False
        normalized_id = int(account_id)
        if normalized_id <= 0:
            return False
        with self._lock:
            if normalized_id not in self._account_ids:
                self._account_ids.append(normalized_id)
            self._use_proxy = self._use_proxy or bool(str(resolved_proxy or "").strip())
        return True

    def snapshot(self) -> tuple[list[int], bool]:
        with self._lock:
            return list(self._account_ids), bool(self._use_proxy)


def enqueue_grok_protocol_oauth(
    account_ids: list[int],
    *,
    concurrency: int,
    use_proxy: bool,
    repository: AccountOAuthRepository | None = None,
    active_account_ids_resolver: Callable[[], set[int]] | None = None,
    task_service: GrokOAuthTaskService | None = None,
) -> dict[str, Any]:
    requested = list(dict.fromkeys(int(value) for value in account_ids if int(value) > 0))
    repository = repository or AccountOAuthRepository()
    active_account_ids_resolver = active_account_ids_resolver or _active_grok_authorize_account_ids
    task_service = task_service or GrokOAuthTaskService()

    oauth_rows = repository.list_for_account_ids(requested)
    has_oauth = {
        int(row.account_id)
        for row in oauth_rows
        if str(row.access_token or "").strip() and str(row.refresh_token or "").strip()
    }
    already_queued = {int(value) for value in active_account_ids_resolver()}
    queued_ids = [
        account_id
        for account_id in requested
        if account_id not in has_oauth and account_id not in already_queued
    ]

    result: dict[str, Any] = {
        "created": False,
        "task_id": None,
        "requested": len(requested),
        "queued": len(queued_ids),
        "skipped_has_oauth": len(set(requested) & has_oauth),
        "skipped_already_queued": len(set(requested) & already_queued),
    }
    if not queued_ids:
        return result

    try:
        task = task_service.create_oauth_task(
            queued_ids,
            "authorize",
            concurrency=max(1, min(int(concurrency or 1), 4)),
            use_proxy=bool(use_proxy),
        )
    except Exception as exc:
        result["error"] = str(exc)
        return result

    result["created"] = True
    result["task_id"] = str(task.get("id") or "") if isinstance(task, dict) else ""
    return result
