from __future__ import annotations

from application.tasks import create_account_check_task
from core.registry import get as get_platform, load_all as load_platforms
from services.task_runtime import task_runtime
from infrastructure.accounts_repository import AccountsRepository


class AccountChecksService:
    def __init__(self, repository: AccountsRepository | None = None):
        self.repository = repository or AccountsRepository()

    def check_async(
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

        load_platforms()
        try:
            get_platform(platform)
        except KeyError as exc:
            raise ValueError(f"Unsupported platform: {platform}") from exc

        selected_ids = self.repository.select_ids_for_platform(platform, normalized_ids)
        if not selected_ids:
            raise ValueError(
                "No accounts found for platform"
                if not normalized_ids
                else "At least one account ID is required"
            )

        task = create_account_check_task(platform, selected_ids)
        task_runtime.wake_up()
        return task
