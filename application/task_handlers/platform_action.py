from __future__ import annotations

from typing import Any

from application.task_logger import TaskLogger
from core.schemas import TASK_STATUS_FAILED, TASK_STATUS_SUCCEEDED
from infrastructure.platform_runtime import PlatformRuntime


def execute_platform_action_task(command_platform: str, payload: dict[str, Any], logger: TaskLogger) -> None:
    account_id = int(payload.get("account_id", 0) or 0)
    action_id = str(payload.get("action_id", ""))
    params = dict(payload.get("params") or {})
    runtime = PlatformRuntime()
    result = runtime.execute_action(command_platform, account_id, action_id, params)
    if not result.ok:
        logger.record_error(result.error)
        logger.finish(TASK_STATUS_FAILED, error=result.error)
        return
    logger.set_result_data(result.data)
    message = ""
    if isinstance(result.data, dict):
        message = str(result.data.get("message", "") or "")
    if message:
        logger.log(message, event_type="summary")
    logger.set_progress(1, 1)
    logger.finish(TASK_STATUS_SUCCEEDED)
