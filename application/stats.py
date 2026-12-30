from __future__ import annotations

from datetime import datetime, timedelta, timezone

from infrastructure.stats_repository import StatsRepository


def _success_rate(success: int, total: int) -> float:
    return round(success / total * 100, 1) if total else 0


def _group_results(rows, key: str) -> list[dict]:
    groups = {}
    for name, status, count in rows:
        group = groups.setdefault(name, {key: name, "success": 0, "failed": 0, "total": 0})
        group["success" if status == "success" else "failed"] += count
        group["total"] += count
    for group in groups.values():
        group["success_rate"] = _success_rate(group["success"], group["total"])
    return list(groups.values())


class StatsService:
    def __init__(self, repository: StatsRepository | None = None):
        self.repository = repository or StatsRepository()

    def overview(self) -> dict:
        counts, accounts, distribution = self.repository.overview()
        total = sum(counts.values())
        success = counts.get("success", 0)
        return {
            "total_registrations": total,
            "success": success,
            "failed": total - success,
            "success_rate": _success_rate(success, total),
            "total_accounts": accounts,
            "account_distribution": distribution,
        }

    def by_platform(self) -> list[dict]:
        groups = _group_results(self.repository.by_platform(), "platform")
        return sorted(groups, key=lambda group: group["total"], reverse=True)

    def by_day(self, days: int, platform: str) -> list[dict]:
        cutoff = datetime.now(timezone.utc) - timedelta(days=days)
        rows = ((str(day) if day else "unknown", status, count) for day, status, count in self.repository.by_day(cutoff, platform))
        return sorted(_group_results(rows, "date"), key=lambda group: group["date"])

    def by_proxy(self) -> list[dict]:
        return [
            {
                "id": proxy_id, "url": url, "success": success, "fail": fail,
                "total": success + fail, "success_rate": _success_rate(success, success + fail), "is_active": active,
            }
            for proxy_id, url, success, fail, active in self.repository.by_proxy()
        ]

    def errors(self, days: int, platform: str, limit: int) -> list[dict]:
        cutoff = datetime.now(timezone.utc) - timedelta(days=days)
        return [{"error": error, "count": count} for error, count in self.repository.errors(cutoff, platform, limit)]
