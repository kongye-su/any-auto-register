from __future__ import annotations

from datetime import datetime, timezone

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from api import account_checks as account_checks_api
from application import account_checks as account_checks_app
from application import tasks
from application.account_checks import AccountChecksService
from core.db import AccountOverviewModel, engine
from domain.accounts import AccountCreateCommand
from infrastructure.accounts_repository import AccountsRepository
from sqlmodel import Session


def _client() -> TestClient:
    app = FastAPI()
    app.include_router(account_checks_api.router, prefix="/api")
    return TestClient(app, raise_server_exceptions=False)


def _create_account(platform: str, email: str) -> int:
    account = AccountsRepository().create(
        AccountCreateCommand(
            platform=platform,
            email=email,
            password="secret",
        )
    )
    return account.id


def _service_with_task_spies(monkeypatch):
    created: list[tuple[str, list[int]]] = []
    wake_calls: list[bool] = []

    def create_task(platform: str, account_ids: list[int]) -> dict:
        created.append((platform, account_ids))
        return {"task_id": "selected-task"}

    monkeypatch.setattr(
        account_checks_app,
        "create_account_check_task",
        create_task,
        raising=False,
    )
    monkeypatch.setattr(
        account_checks_app.task_runtime,
        "wake_up",
        lambda: wake_calls.append(True),
    )
    return AccountChecksService(repository=AccountsRepository()), created, wake_calls


def test_check_route_passes_validated_payload(monkeypatch):
    captured: dict = {}

    def check_async(platform: str, ids: list[int]) -> dict:
        captured.update(platform=platform, ids=ids)
        return {"task_id": "selected-task"}

    monkeypatch.setattr(
        account_checks_api.service,
        "check_async",
        check_async,
        raising=False,
    )

    with _client() as client:
        response = client.post(
            "/api/accounts/check",
            json={"platform": "grok", "ids": [7, 3]},
        )

    assert response.status_code == 200
    assert response.json() == {"task_id": "selected-task"}
    assert captured == {"platform": "grok", "ids": [7, 3]}


def test_check_route_empty_ids_checks_all_platform_accounts(monkeypatch):
    captured: dict = {}

    def check_async(platform: str, ids: list[int]) -> dict:
        captured.update(platform=platform, ids=ids)
        return {"task_id": "all-task"}

    monkeypatch.setattr(
        account_checks_api.service,
        "check_async",
        check_async,
        raising=False,
    )

    with _client() as client:
        response = client.post(
            "/api/accounts/check",
            json={"platform": "grok", "ids": []},
        )

    assert response.status_code == 200
    assert response.json() == {"task_id": "all-task"}
    assert captured == {"platform": "grok", "ids": []}


@pytest.mark.parametrize("platform", ["", "   "])
def test_check_route_rejects_empty_platform(platform):
    with _client() as client:
        response = client.post(
            "/api/accounts/check",
            json={"platform": platform, "ids": [1]},
        )

    assert response.status_code == 400


def test_check_route_converts_service_value_error(monkeypatch):
    def reject(*_args):
        raise ValueError("selected accounts are invalid")

    monkeypatch.setattr(
        account_checks_api.service,
        "check_async",
        reject,
        raising=False,
    )

    with _client() as client:
        response = client.post(
            "/api/accounts/check",
            json={"platform": "grok", "ids": [1]},
        )

    assert response.status_code == 400
    assert response.json() == {"detail": "selected accounts are invalid"}


@pytest.mark.parametrize("platform", ["chatgpt", "grok"])
def test_service_accepts_supported_platforms(monkeypatch, platform):
    account_id = _create_account(platform, f"{platform}@example.com")
    service, created, wake_calls = _service_with_task_spies(monkeypatch)

    result = service.check_async(platform, [account_id])

    assert result == {"task_id": "selected-task"}
    assert created == [(platform, [account_id])]
    assert wake_calls == [True]


def test_service_int_converts_and_deduplicates_ids_in_request_order(monkeypatch):
    first = _create_account("grok", "first@example.com")
    second = _create_account("grok", "second@example.com")
    repository = AccountsRepository()
    select_calls: list[tuple[str, list[int]]] = []

    original = repository.select_ids_for_platform

    def tracked(platform: str, ids: list[int]):
        select_calls.append((platform, list(ids)))
        return original(platform, ids)

    repository.select_ids_for_platform = tracked  # type: ignore[method-assign]
    service, created, _wake = _service_with_task_spies(monkeypatch)
    service.repository = repository

    service.check_async("grok", [str(second), first, second])  # type: ignore[arg-type]

    assert select_calls == [("grok", [second, first])]
    assert created == [("grok", [second, first])]


def test_service_rejects_unknown_platform(monkeypatch):
    service, created, wake_calls = _service_with_task_spies(monkeypatch)

    with pytest.raises(ValueError, match="Unsupported platform"):
        service.check_async("not-a-platform", [1])

    assert created == []
    assert wake_calls == []


def test_service_keeps_only_existing_ids_for_platform(monkeypatch):
    account_id = _create_account("grok", "exists@example.com")
    service, created, wake_calls = _service_with_task_spies(monkeypatch)

    result = service.check_async("grok", [account_id, 999_999])

    assert result == {"task_id": "selected-task"}
    assert created == [("grok", [account_id])]
    assert wake_calls == [True]


def test_service_keeps_only_ids_matching_platform(monkeypatch):
    grok_id = _create_account("grok", "grok@example.com")
    other_id = _create_account("chatgpt", "chatgpt@example.com")
    service, created, wake_calls = _service_with_task_spies(monkeypatch)

    result = service.check_async("grok", [grok_id, other_id])

    assert result == {"task_id": "selected-task"}
    assert created == [("grok", [grok_id])]
    assert wake_calls == [True]


def test_service_empty_ids_checks_all_platform_accounts(monkeypatch):
    first = _create_account("grok", "first-all@example.com")
    second = _create_account("grok", "second-all@example.com")
    _create_account("chatgpt", "other-all@example.com")
    service, created, wake_calls = _service_with_task_spies(monkeypatch)

    result = service.check_async("grok", [])

    assert result == {"task_id": "selected-task"}
    assert len(created) == 1
    assert created[0][0] == "grok"
    assert set(created[0][1]) == {first, second}
    assert wake_calls == [True]


def test_check_task_payload_contains_platform_and_ids_only():
    from core.db import TaskModel

    task = tasks.create_account_check_task("grok", [9, 4])
    stored = tasks.get_task(task["task_id"])
    assert stored is not None
    assert stored["type"] == tasks.TASK_TYPE_ACCOUNT_CHECK
    assert stored["platform"] == "grok"
    with Session(engine) as session:
        model = session.get(TaskModel, task["task_id"])
        assert model is not None
        assert model.get_payload() == {
            "platform": "grok",
            "account_ids": [9, 4],
        }


def test_single_check_uses_check_valid_and_overview(monkeypatch):
    account_id = _create_account("grok", "legacy@example.com")
    calls: list[str] = []

    class OverviewPlatform:
        def __init__(self, config=None):
            self.config = config
            self._last_check_overview = {}

        def check_valid(self, _account):
            calls.append("check_valid")
            self._last_check_overview = {
                "plan": "super",
                "lifecycle_status": "subscribed",
                "check_source": "test",
            }
            return True

        def get_last_check_overview(self):
            return dict(self._last_check_overview)

    monkeypatch.setattr(tasks, "get", lambda _platform: OverviewPlatform)

    valid, result = tasks._run_single_account_check(account_id)

    assert calls == ["check_valid"]
    assert valid is True
    assert result["valid"] is True
    with Session(engine) as session:
        overview = session.get(AccountOverviewModel, account_id)
        summary = overview.get_summary()
    assert overview.validity_status == "valid"
    assert overview.lifecycle_status == "subscribed"
    assert overview.plan == "super"
    assert summary["check_source"] == "test"


@pytest.mark.parametrize(
    ("web_status", "expected_valid", "expected_lifecycle", "expected_plan", "error_code"),
    [
        ("valid", True, "registered", "unknown", ""),
        ("invalid", False, "invalid", "heavy", "credential_rejected"),
    ],
)
def test_real_grok_web_check_persists_normalized_state_without_changing_oauth(
    monkeypatch,
    web_status,
    expected_valid,
    expected_lifecycle,
    expected_plan,
    error_code,
):
    from platforms.grok import account_status as grok_account_status
    from platforms.grok import plugin as grok_plugin

    oauth_summary = {
        "oauth_access_token": "access-token",
        "oauth_refresh_token": "refresh-token",
        "oauth_expires_at": "2099-01-01T00:00:00+00:00",
    }
    old_checked_at = datetime(2020, 1, 1, tzinfo=timezone.utc)
    old_checked_at_text = old_checked_at.isoformat()

    account = AccountsRepository().create(
        AccountCreateCommand(
            platform="grok",
            email=f"grok-{web_status}@example.com",
            password="secret",
            credentials={"sso": "sso-token", "sso_rw": "rw-token"},
            lifecycle_status="subscribed",
            validity_status="valid",
            plan="heavy",
        )
    )
    with Session(engine) as session:
        overview = session.get(AccountOverviewModel, account.id)
        summary = overview.get_summary()
        summary.update(
            {
                **oauth_summary,
                "checked_at": old_checked_at_text,
                "check_source": "old_sso_check",
                "check_error_code": "old_sso_error",
            }
        )
        overview.lifecycle_status = "subscribed"
        overview.validity_status = "valid"
        overview.plan = "heavy"
        overview.checked_at = old_checked_at
        overview.set_summary(summary)
        session.add(overview)
        session.commit()

    class FakeGrokWebStatusClient:
        def __init__(self, **kwargs):
            assert kwargs == {}

        def check(self, _sso):
            return grok_account_status.WebCheck(
                status=web_status,
                plan="unknown",
                error_code=error_code,
            )

    monkeypatch.setattr(grok_plugin, "GrokWebStatusClient", FakeGrokWebStatusClient)
    assert tasks.get("grok") is grok_plugin.GrokPlatform

    valid, result = tasks._run_single_account_check(account.id)

    with Session(engine) as session:
        overview = session.get(AccountOverviewModel, account.id)
        summary = overview.get_summary()

    assert result["valid"] is expected_valid
    assert valid is expected_valid
    assert overview.validity_status == ("valid" if expected_valid else "invalid")
    assert overview.lifecycle_status == expected_lifecycle
    assert overview.plan == expected_plan
    assert overview.checked_at != old_checked_at
    assert summary["checked_at"] != old_checked_at_text
    assert summary["check_source"] == "grok_web"
    assert summary["check_error_code"] == error_code
    assert {key: summary[key] for key in oauth_summary} == oauth_summary


def test_check_executor_runs_only_payload_ids_in_order_and_counts_statuses(monkeypatch):
    selected_emails = [
        "valid@example.com",
        "invalid@example.com",
        "error@example.com",
    ]
    selected_ids = [_create_account("grok", email) for email in selected_emails]
    _create_account("grok", "unselected@example.com")
    outcomes = {
        "valid@example.com": True,
        "invalid@example.com": False,
    }
    calls: list[str] = []

    class OutcomePlatform:
        def __init__(self, config=None):
            self.config = config

        def check_valid(self, account):
            calls.append(account.email)
            if account.email == "error@example.com":
                raise RuntimeError("upstream failed")
            return outcomes[account.email]

    monkeypatch.setattr(tasks, "get", lambda _platform: OutcomePlatform)
    task = tasks.create_account_check_task("grok", selected_ids)

    tasks.execute_task(task["task_id"])

    stored = tasks.get_task(task["task_id"])
    assert calls == selected_emails
    assert "unselected@example.com" not in calls
    assert stored is not None
    assert stored["status"] == tasks.TASK_STATUS_SUCCEEDED
    assert stored["progress_detail"] == {
        "current": len(selected_ids),
        "total": len(selected_ids),
        "label": f"{len(selected_ids)}/{len(selected_ids)}",
    }
    assert stored["error_count"] == 1
    assert stored["success"] == 2
    assert stored["data"] == {
        "valid": 1,
        "invalid": 1,
        "error": 1,
    }


def test_check_executor_fails_task_when_every_check_errors(monkeypatch):
    account_ids = [
        _create_account("grok", "failure-one@example.com"),
        _create_account("grok", "failure-two@example.com"),
    ]

    class FailingPlatform:
        def __init__(self, config=None):
            self.config = config

        def check_valid(self, _account):
            raise RuntimeError("check failed")

    monkeypatch.setattr(tasks, "get", lambda _platform: FailingPlatform)
    task = tasks.create_account_check_task("grok", account_ids)

    tasks.execute_task(task["task_id"])

    stored = tasks.get_task(task["task_id"])
    assert stored is not None
    assert stored["status"] == tasks.TASK_STATUS_FAILED
    assert stored["data"] == {
        "valid": 0,
        "invalid": 0,
        "error": 2,
    }
