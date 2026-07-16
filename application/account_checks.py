from __future__ import annotations

from application.tasks import create_account_check_all_task,create_account_check_batch_task, create_account_check_task
from core.registry import get as get_platform, load_all as load_platforms
from services.task_runtime import task_runtime
from infrastructure.accounts_repository import AccountsRepository


class AccountChecksService:
    def __init__(self, repository: AccountsRepository | None = None):
        self.repository = repository or AccountsRepository()

    def check_all_async(self, platform: str = "") -> dict:
        task = create_account_check_all_task(platform or "")
        task_runtime.wake_up()
        return task

    def check_one_async(self, account_id: int) -> dict | None:
        if not self.repository.get(account_id):
            return None
        task = create_account_check_task(account_id)
        task_runtime.wake_up()
        return task

    def check_selected_async(
        self,
        platform: str,
        account_ids: list[int],
    ) -> dict:
        platform = str(platform or "").strip()
        if not platform:
            raise ValueError("Platform is required")

        normalized_ids: list[int] = []
        seen: set[int] = set()
        try:
            for value in account_ids or []:
                account_id = int(value)
                if account_id <= 0:
                    raise ValueError("Account IDs must be positive")
                if account_id not in seen:
                    seen.add(account_id)
                    normalized_ids.append(account_id)
        except (TypeError, ValueError) as exc:
            raise ValueError("Account IDs must be positive integers") from exc
        if not normalized_ids:
            raise ValueError("At least one account ID is required")

        load_platforms()
        try:
            get_platform(platform)
        except KeyError as exc:
            raise ValueError(f"Unsupported platform: {platform}") from exc

        selected_ids = self.repository.select_ids_for_platform(platform, normalized_ids)
        if not selected_ids:
            raise ValueError("At least one account ID is required")

        task = create_account_check_batch_task(platform, selected_ids)
        task_runtime.wake_up()
        return task
