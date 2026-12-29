"""定时任务调度 - 账号有效性检测、trial 到期提醒"""
from datetime import datetime, timezone

from sqlmodel import Session, select

from .base_platform import RegisterConfig
from .db import engine, AccountModel, AccountStateModel, AccountSubscriptionModel
from .platform_accounts import build_platform_account
from .registry import get, load_all
import threading
import time


def _utcnow_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


class Scheduler:
    def __init__(self):
        self._running = False
        self._thread: threading.Thread = None

    def start(self):
        if self._running:
            return
        self._running = True
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()
        print("[Scheduler] 已启动")

    def stop(self):
        self._running = False

    def _loop(self):
        while self._running:
            try:
                self.check_trial_expiry()
            except Exception as e:
                print(f"[Scheduler] 错误: {e}")
            # 每小时检查一次
            time.sleep(3600)

    def check_trial_expiry(self):
        """检查 trial 到期账号，更新状态"""
        now = int(datetime.now(timezone.utc).timestamp())
        with Session(engine) as s:
            accounts = s.exec(select(AccountModel)).all()
            updated = 0
            for acc in accounts:
                subscription = s.get(AccountSubscriptionModel, acc.id)
                if not subscription or subscription.subscription_status != "trial":
                    continue
                if subscription.expires_at and int(subscription.expires_at.timestamp()) < now:
                    subscription.subscription_status = "expired"
                    s.add(subscription)
                    updated += 1
            s.commit()
            if updated:
                print(f"[Scheduler] {updated} 个 trial 账号已到期")

    def check_accounts_valid(self, platform: str = None, limit: int = 50):
        """批量检测账号有效性"""
        load_all()
        with Session(engine) as s:
            q = select(AccountModel)
            if platform:
                q = q.where(AccountModel.platform == platform)
            q = q.order_by(AccountModel.created_at.desc(), AccountModel.id.desc())
            accounts = s.exec(q.limit(limit)).all()
            accounts = [
                acc for acc in accounts
                if (s.get(AccountStateModel, acc.id) is None or s.get(AccountStateModel, acc.id).account_status == "valid")
            ]

        results = {"valid": 0, "invalid": 0, "error": 0}
        for acc in accounts:
            try:
                PlatformCls = get(acc.platform)
                plugin = PlatformCls(config=RegisterConfig())
                with Session(engine) as s:
                    current = s.get(AccountModel, acc.id)
                    if not current:
                        continue
                    account_obj = build_platform_account(s, current)
                valid = plugin.check_valid(account_obj)
                with Session(engine) as s:
                    a = s.get(AccountModel, acc.id)
                    if a:
                        state = s.get(AccountStateModel, a.id) or AccountStateModel(account_id=a.id, account_status="valid")
                        state.account_status = "valid" if valid else "invalid"
                        state.checked_at = datetime.now(timezone.utc)
                        state.check_error = ""
                        if hasattr(plugin, "get_last_check_overview"):
                            overview = plugin.get_last_check_overview() or {}
                            actual_email = overview.get("actual_email") or overview.get("remote_email")
                            state.actual_email = str(actual_email) if actual_email and actual_email != a.email else ""
                        s.add(state)
                        s.commit()
                if valid:
                    results["valid"] += 1
                else:
                    results["invalid"] += 1
            except Exception:
                results["error"] += 1
        return results


scheduler = Scheduler()
