from __future__ import annotations

from typing import Any

from application.task_logger import TaskLogger
from core.schemas import TASK_STATUS_CANCELLED, TASK_STATUS_FAILED, TASK_STATUS_SUCCEEDED
from infrastructure.accounts_repository import AccountsRepository
from infrastructure.platform_runtime import PlatformRuntime


def _run_single_account_check(
    account_id: int, platform: str, logger: TaskLogger | None = None,
) -> tuple[bool, dict[str, Any]]:
    repository = AccountsRepository()
    account = repository.get_platform_account(account_id)
    if account is None or account.platform != platform:
        raise ValueError(f"{platform} account does not exist")
    valid, overview = PlatformRuntime().check_validity(account)
    repository.record_validity(account_id, valid, overview, include_subscription_usage=True)
    result = {"account_id": account_id, "valid": bool(valid), "platform": platform, "email": account.email}
    if logger:
        logger.log(f"{account.email}: {'有效' if valid else '失效'}")
    return valid, result


def execute_account_check_task(platform: str, payload: dict[str, Any], logger: TaskLogger) -> None:
    try:
        account_ids = [int(value) for value in payload.get("account_ids", [])]
    except (TypeError, ValueError) as exc:
        logger.finish(TASK_STATUS_FAILED, error=f"Invalid account IDs: {exc}")
        return

    results = {
        "valid": 0,
        "invalid": 0,
        "error": 0,
    }
    total = len(account_ids)
    logger.set_progress(0, total)
    if total == 0:
        logger.set_result_data(results)
        logger.finish(TASK_STATUS_SUCCEEDED)
        return

    for index, account_id in enumerate(account_ids, start=1):
        if logger.is_cancel_requested():
            logger.set_result_data(results)
            logger.finish(TASK_STATUS_CANCELLED, error="账号检测任务已取消")
            return

        try:
            valid, _ = _run_single_account_check(account_id, platform, logger)
            if valid:
                results["valid"] += 1
            else:
                results["invalid"] += 1
            logger.record_success()
        except Exception as exc:
            results["error"] += 1
            error = f"account {account_id}: {exc}"
            logger.record_error(error)
            logger.log(error, level="error")
        logger.set_progress(index, total)

    logger.set_result_data(results)
    if results["error"] == total:
        logger.finish(TASK_STATUS_FAILED, error="所选账号检测全部失败")
    else:
        logger.finish(TASK_STATUS_SUCCEEDED)
