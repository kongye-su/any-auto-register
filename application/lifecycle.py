from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone

from infrastructure.accounts_repository import AccountsRepository
from infrastructure.config_repository import ConfigRepository
from infrastructure.platform_runtime import PlatformRuntime

logger = logging.getLogger(__name__)
_SWITCHES = {name: f"lifecycle_{name}" for name in ("enabled", "warning", "check", "refresh", "cpa_sync")}
_INACTIVE = {"invalid", "banned", "locked"}


class LifecycleService:
    def __init__(self):
        self.accounts = AccountsRepository()
        self.platforms = PlatformRuntime()
        self.config = ConfigRepository()

    def get_settings(self) -> dict[str, bool]:
        values = self.config.get_switches(dict.fromkeys(_SWITCHES.values(), True))
        return {name: values[key] for name, key in _SWITCHES.items()}

    def update_settings(self, values: dict[str, bool]) -> dict[str, bool]:
        self.config.set_switches({_SWITCHES[name]: value for name, value in values.items()})
        return self.get_settings()

    def check_accounts_validity(self, *, platform: str = "", limit: int = 100) -> dict[str, int]:
        results = {"valid": 0, "invalid": 0, "error": 0, "skipped": 0}
        for target in self.accounts.lifecycle_accounts(platform, limit):
            if target.subscription_status not in {"", "free", "trial", "subscribed"}:
                results["skipped"] += 1
                continue
            try:
                valid, overview = self.platforms.check_validity(target.account)
                self.accounts.record_validity(target.id, valid, overview)
                results["valid" if valid else "invalid"] += 1
            except Exception:
                results["error"] += 1
                logger.exception("Account validity check failed for account %s", target.id)
        return results

    def refresh_expiring_tokens(self, *, platform: str = "", limit: int = 50) -> dict[str, int]:
        cutoff = datetime.now(timezone.utc) + timedelta(hours=24)
        results = {"refreshed": 0, "failed": 0, "skipped": 0}
        for target in self.accounts.lifecycle_accounts(platform, limit):
            if target.status in _INACTIVE or (target.token_expiry and target.token_expiry > cutoff):
                results["skipped"] += 1
                continue
            try:
                tokens = self.platforms.refresh_tokens(target.account)
                saved = tokens is not None and self.accounts.save_refreshed_tokens(target.id, tokens)
                results["refreshed" if saved else "skipped"] += 1
            except Exception:
                results["failed"] += 1
                logger.exception("Token refresh failed for account %s", target.id)
        return results

    def refresh_and_sync_cpa(self, *, limit: int = 200) -> dict[str, int]:
        results = {"refreshed": 0, "uploaded": 0, "dead": 0, "skipped": 0, "error": 0}
        for target in self.accounts.lifecycle_accounts("chatgpt", limit):
            if target.status in _INACTIVE:
                results["skipped"] += 1
                continue
            try:
                tokens = self.platforms.refresh_tokens(target.account, for_cpa=True)
                if tokens is None or not self.accounts.save_refreshed_tokens(target.id, tokens):
                    results["skipped"] += 1
                    continue
                results["refreshed"] += 1
                outcome, message = self.platforms.refresh_and_sync_cpa(target.account, tokens)
                if outcome == "dead":
                    self.accounts.record_validity(target.id, False, {}, error=message)
                elif outcome == "error":
                    logger.warning("CPA sync failed for account %s: %s", target.id, message)
                if outcome != "refreshed":
                    results[outcome] += 1
            except Exception:
                results["error"] += 1
                logger.exception("CPA sync failed for account %s", target.id)
        return results

    def flag_expiring_trials(self, *, hours_warning: int = 48) -> dict[str, int]:
        return self.accounts.flag_expiring_trials(hours_warning=hours_warning)
