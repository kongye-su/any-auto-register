from __future__ import annotations

import pytest
from sqlmodel import Session, select

from application.task_handlers.account_check import _run_single_account_check, execute_account_check_task
from core.schemas import Account
from platforms.base import BasePlatform
from db.database import AccountModel, AccountStateModel, AccountSubscriptionModel, engine


class _CaptureLogger:
    def __init__(self):
        self.messages: list[str] = []

    def log(self, message: str) -> None:
        self.messages.append(message)


class _BatchLogger(_CaptureLogger):
    def __init__(self):
        super().__init__()
        self.result_data: dict | None = None

    def set_progress(self, current: int, total: int) -> None:
        pass

    def is_cancel_requested(self) -> bool:
        return False

    def set_result_data(self, result_data: dict) -> None:
        self.result_data = result_data

    def finish(self, status: str, error: str = "") -> None:
        pass

    def record_error(self, error: str) -> None:
        raise AssertionError(error)


@pytest.mark.parametrize(
    ("valid", "expected_valid"),
    [(True, True), (False, False)],
)
def test_default_account_check_uses_check_valid(
    monkeypatch,
    valid: bool,
    expected_valid: bool,
):
    with Session(engine) as session:
        model = AccountModel(platform="test", email="user@example.com", password="secret")
        session.add(model)
        session.commit()
        session.refresh(model)
        account_id = int(model.id or 0)

    class BooleanCheckPlatform(BasePlatform):
        def __init__(self, config=None):
            self.config = config

        def check_valid(self, account: Account) -> bool:
            return valid

    monkeypatch.setattr("infrastructure.platform_runtime.get", lambda _platform: BooleanCheckPlatform)

    actual_valid, result = _run_single_account_check(account_id, "test")

    assert actual_valid is expected_valid
    assert result["valid"] is expected_valid


def test_task_persists_overview_plan_and_lifecycle(monkeypatch):
    with Session(engine) as session:
        model = AccountModel(platform="test", email="overview@example.com", password="secret")
        session.add(model)
        session.commit()
        session.refresh(model)
        account_id = int(model.id or 0)
        session.add(AccountStateModel(account_id=account_id, account_status="valid"))
        session.commit()

    class OverviewPlatform(BasePlatform):
        def __init__(self, config=None):
            self.config = config
            self._last_check_overview = {}

        def check_valid(self, account: Account) -> bool:
            self._last_check_overview = {
                "plan": "super",
                "lifecycle_status": "subscribed",
                "check_source": "structured",
            }
            return True

        def get_last_check_overview(self) -> dict:
            return dict(self._last_check_overview)

    monkeypatch.setattr("infrastructure.platform_runtime.get", lambda _platform: OverviewPlatform)
    monkeypatch.setattr(
        "platforms.registry.normalize_platform_plan",
        lambda _platform, value: str(value or "unknown"),
    )
    logger = _CaptureLogger()

    valid, result = _run_single_account_check(account_id, "test", logger)

    assert valid is True
    assert result["valid"] is True
    assert logger.messages == ["overview@example.com: 有效"]
    with Session(engine) as session:
        state = session.get(AccountStateModel, account_id)
        subscription = session.get(AccountSubscriptionModel, account_id)

    assert state.account_status == "valid"
    assert state.checked_at
    assert subscription.subscription_status == "subscribed"
    assert subscription.subscription_plan == "super"


def test_check_counts_valid_invalid_and_error(monkeypatch):
    with Session(engine) as session:
        model = AccountModel(platform="batch-test", email="user@example.com", password="secret")
        session.add(model)
        session.commit()
        session.refresh(model)
        account_id = int(model.id or 0)

    monkeypatch.setattr(
        "application.task_handlers.account_check._run_single_account_check",
        lambda _account_id, _platform, _logger: (True, {"valid": True}),
    )
    logger = _BatchLogger()

    def record_success(self=logger):
        pass

    logger.record_success = record_success  # type: ignore[attr-defined]

    execute_account_check_task(
        "batch-test",
        {"account_ids": [account_id]},
        logger,
    )

    assert logger.result_data == {"valid": 1, "invalid": 0, "error": 0}
