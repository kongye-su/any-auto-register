from __future__ import annotations

from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from typing import Any

from application.task_logger import TaskLogger
from application.grok_oauth import GrokOAuthService
from core.schemas import TASK_STATUS_CANCELLED, TASK_STATUS_FAILED, TASK_STATUS_SUCCEEDED
from infrastructure.provider_factory import proxy_pool
from infrastructure.accounts_repository import AccountsRepository


def execute_oauth_task(command_platform: str, payload: dict[str, Any], logger: TaskLogger) -> None:
    account_ids = [int(value) for value in payload.get("account_ids", [])]
    mode = str(payload.get("mode") or "")
    total = len(account_ids)
    concurrency = min(
        max(int(payload.get("concurrency", 1) or 1), 1),
        max(total, 1),
        5,
    )
    use_proxy = bool(payload.get("use_proxy", False))
    if mode not in {"authorize", "refresh"}:
        logger.finish(TASK_STATUS_FAILED, error=f"Unsupported OAuth mode: {mode}")
        return

    results = {"authorized": 0, "refreshed": 0, "skipped": 0, "failed": 0}
    logger.set_progress(0, total)
    logger.log(
        f"OAuth 配置: 模式 {mode}, 线程 {concurrency}, "
        f"代理 {'开启' if use_proxy else '关闭'}"
    )
    service_factory = {"grok": GrokOAuthService}.get(command_platform)
    if service_factory is None:
        logger.finish(TASK_STATUS_FAILED, error=f"Unsupported OAuth platform: {command_platform}")
        return
    repository = AccountsRepository()
    service = service_factory()

    def _process_one(account_id: int) -> tuple[str, str, str]:
        email = f"account {account_id}"
        resolved_proxy: str | None = None
        try:
            if logger.is_cancel_requested():
                return "cancelled", email, ""
            account = repository.get(account_id)
            email = account.email if account else email
            if account is None or account.platform != command_platform:
                raise ValueError(f"{command_platform} account does not exist")

            def _resolve_proxy() -> str | None:
                nonlocal resolved_proxy
                resolved_proxy = proxy_pool.get_next()
                if not resolved_proxy:
                    raise RuntimeError("OAuth 已启用代理，但代理池中没有可用代理")
                return resolved_proxy

            outcome = service.process_account(
                account,
                mode=mode,
                log_fn=logger.log,
                proxy_resolver=_resolve_proxy if use_proxy else None,
            )
            action = str(outcome.get("action") or "")
            if action not in {"authorized", "refreshed", "skipped"}:
                raise RuntimeError(f"Unknown Grok OAuth result: {action}")
            if resolved_proxy:
                try:
                    proxy_pool.report_success(resolved_proxy)
                except Exception:
                    pass
            return action, email, ""
        except Exception as exc:
            if resolved_proxy:
                try:
                    proxy_pool.report_fail(resolved_proxy)
                except Exception:
                    pass
            error = f"{email}: {exc}"
            return "failed", email, error

    submitted = 0
    completed_count = 0
    futures: dict[Any, int] = {}
    with ThreadPoolExecutor(max_workers=concurrency) as pool:
        while submitted < total and len(futures) < concurrency:
            account_id = account_ids[submitted]
            futures[pool.submit(_process_one, account_id)] = account_id
            submitted += 1

        while futures:
            done, _ = wait(set(futures.keys()), return_when=FIRST_COMPLETED)
            for future in done:
                account_id = futures.pop(future, 0)
                try:
                    action, email, error = future.result()
                except Exception as exc:
                    action = "failed"
                    email = f"account {account_id}"
                    error = f"{email}: {exc}"
                if action == "cancelled":
                    continue
                if action == "failed":
                    results["failed"] += 1
                    logger.record_error(error)
                    logger.log(error, level="error")
                else:
                    results[action] += 1
                    logger.record_success()
                    logger.log(f"{email}: OAuth {action}")
                completed_count += 1
                logger.set_progress(completed_count, total)

            while (
                submitted < total
                and len(futures) < concurrency
                and not logger.is_cancel_requested()
            ):
                account_id = account_ids[submitted]
                futures[pool.submit(_process_one, account_id)] = account_id
                submitted += 1

    if logger.is_cancel_requested():
        logger.set_result_data(results)
        logger.finish(TASK_STATUS_CANCELLED, error="OAuth task cancelled")
        return

    logger.set_result_data(results)
    logger.log(
        "OAuth completed: "
        f"authorized {results['authorized']}, refreshed {results['refreshed']}, "
        f"skipped {results['skipped']}, failed {results['failed']}",
        event_type="summary",
    )
    completed = results["authorized"] + results["refreshed"] + results["skipped"]
    if results["failed"] and completed == 0:
        logger.finish(TASK_STATUS_FAILED, error="All OAuth operations failed")
    else:
        logger.finish(TASK_STATUS_SUCCEEDED)
