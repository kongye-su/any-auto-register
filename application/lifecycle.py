from __future__ import annotations

from core import lifecycle


class LifecycleService:
    # shortcut: delegates to core.lifecycle, replace when phase 4.3 moves the lifecycle logic
    def check_accounts_validity(self, *, platform: str, limit: int) -> dict:
        return lifecycle.check_accounts_validity(platform=platform, limit=limit)

    def refresh_expiring_tokens(self, *, platform: str, limit: int) -> dict:
        return lifecycle.refresh_expiring_tokens(platform=platform, limit=limit)

    def flag_expiring_trials(self, *, hours_warning: int) -> dict:
        return lifecycle.flag_expiring_trials(hours_warning=hours_warning)

    def get_status(self) -> dict:
        return lifecycle.lifecycle_manager.get_status()
