from __future__ import annotations

import pytest
from sqlmodel import Session, select

from application.tasks import _execute_account_check_batch_task, _run_single_account_check
from core.account_graph import patch_account_graph
from core.base_platform import Account, BasePlatform
from core.db import AccountModel, AccountOverviewModel, engine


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

    monkeypatch.setattr("application.tasks.get", lambda _platform: BooleanCheckPlatform)

    actual_valid, result = _run_single_account_check(account_id)

    assert actual_valid is expected_valid
    assert result["valid"] is expected_valid


def test_task_persists_overview_plan_and_lifecycle(monkeypatch):
    with Session(engine) as session:
        model = AccountModel(platform="test", email="overview@example.com", password="secret")
        session.add(model)
        session.commit()
        session.refresh(model)
        account_id = int(model.id or 0)
        patch_account_graph(
            session,
            model,
            lifecycle_status="registered",
            validity_status="unknown",
            summary_updates={"existing": "kept"},
        )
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

    monkeypatch.setattr("application.tasks.get", lambda _platform: OverviewPlatform)
    monkeypatch.setattr(
        "core.registry.normalize_platform_plan",
        lambda _platform, value: str(value or "unknown"),
    )
    logger = _CaptureLogger()

    valid, result = _run_single_account_check(account_id, logger)

    assert valid is True
    assert result["valid"] is True
    assert logger.messages == ["overview@example.com: 有效"]
    with Session(engine) as session:
        overview = session.exec(
            select(AccountOverviewModel).where(AccountOverviewModel.account_id == account_id)
        ).one()
        summary = overview.get_summary()

    assert overview.validity_status == "valid"
    assert overview.lifecycle_status == "subscribed"
    assert overview.plan == "super"
    assert summary["existing"] == "kept"
    assert summary["check_source"] == "structured"
    assert summary["checked_at"]
    assert summary["valid"] is True


def test_batch_check_counts_valid_invalid_and_error(monkeypatch):
    with Session(engine) as session:
        model = AccountModel(platform="batch-test", email="user@example.com", password="secret")
        session.add(model)
        session.commit()
        session.refresh(model)
        account_id = int(model.id or 0)

    monkeypatch.setattr(
        "application.tasks._run_single_account_check",
        lambda _account_id, _logger: (True, {"valid": True}),
    )
    logger = _BatchLogger()

    def record_success(self=logger):
        pass

    logger.record_success = record_success  # type: ignore[attr-defined]

    _execute_account_check_batch_task(
        {"platform": "batch-test", "account_ids": [account_id]},
        logger,
    )

    assert logger.result_data == {"valid": 1, "invalid": 0, "error": 0}
