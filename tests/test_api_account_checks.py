from __future__ import annotations

from datetime import datetime, timezone

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from api import account_checks as account_checks_api
from application.task_commands import TaskCommandsService
from application.task_handlers.account_check import _run_single_account_check
from application.tasks import TaskExecutionService
from application.tasks_query import TasksQueryService
from core.schemas import TASK_STATUS_FAILED, TASK_STATUS_SUCCEEDED, TASK_TYPE_ACCOUNT_CHECK
from infrastructure import platform_runtime
from application.account_checks import AccountChecksService
from core.db import AccountOAuthCredentialModel, AccountStateModel, AccountSubscriptionModel, engine
from infrastructure.accounts_repository import AccountsRepository
from sqlmodel import Session


def _client() -> TestClient:
    app = FastAPI()
    app.include_router(account_checks_api.router, prefix="/api")
    return TestClient(app, raise_server_exceptions=False)


def _create_account(platform: str, email: str) -> int:
    account = AccountsRepository().create(
        platform=platform,
        email=email,
        password="secret",
    )
    return account.id


def _service_with_task_spies(monkeypatch):
    created: list[tuple[str, list[int]]] = []

    def create_task(_service, platform: str, account_ids: list[int]) -> dict:
        created.append((platform, account_ids))
        return {"task_id": "selected-task"}

    monkeypatch.setattr(
        TaskCommandsService,
        "create_account_check_task",
        create_task,
    )
    return AccountChecksService(repository=AccountsRepository()), created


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
    service, created = _service_with_task_spies(monkeypatch)

    result = service.check_async(platform, [account_id])

    assert result == {"task_id": "selected-task"}
    assert created == [(platform, [account_id])]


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
    service, created = _service_with_task_spies(monkeypatch)
    service.repository = repository

    service.check_async("grok", [str(second), first, second])  # type: ignore[arg-type]

    assert select_calls == [("grok", [second, first])]
    assert created == [("grok", [second, first])]


def test_service_rejects_unknown_platform(monkeypatch):
    service, created = _service_with_task_spies(monkeypatch)

    with pytest.raises(ValueError, match="Unsupported platform"):
        service.check_async("not-a-platform", [1])

    assert created == []


def test_service_keeps_only_existing_ids_for_platform(monkeypatch):
    account_id = _create_account("grok", "exists@example.com")
    service, created = _service_with_task_spies(monkeypatch)

    result = service.check_async("grok", [account_id, 999_999])

    assert result == {"task_id": "selected-task"}
    assert created == [("grok", [account_id])]


def test_service_keeps_only_ids_matching_platform(monkeypatch):
    grok_id = _create_account("grok", "grok@example.com")
    other_id = _create_account("chatgpt", "chatgpt@example.com")
    service, created = _service_with_task_spies(monkeypatch)

    result = service.check_async("grok", [grok_id, other_id])

    assert result == {"task_id": "selected-task"}
    assert created == [("grok", [grok_id])]


def test_service_empty_ids_checks_all_platform_accounts(monkeypatch):
    first = _create_account("grok", "first-all@example.com")
    second = _create_account("grok", "second-all@example.com")
    _create_account("chatgpt", "other-all@example.com")
    service, created = _service_with_task_spies(monkeypatch)

    result = service.check_async("grok", [])

    assert result == {"task_id": "selected-task"}
    assert len(created) == 1
    assert created[0][0] == "grok"
    assert set(created[0][1]) == {first, second}


def test_check_task_stores_platform_separately_from_payload():
    from core.db import TaskModel

    task = TaskCommandsService().create_account_check_task("grok", [9, 4])
    stored = TasksQueryService().get_task(task["task_id"])
    assert stored is not None
    assert stored["type"] == TASK_TYPE_ACCOUNT_CHECK
    assert stored["platform"] == "grok"
    with Session(engine) as session:
        model = session.get(TaskModel, task["task_id"])
        assert model is not None
        assert model.platform == "grok"
        assert model.get_payload() == {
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

    monkeypatch.setattr(platform_runtime, "get", lambda _platform: OverviewPlatform)

    valid, result = _run_single_account_check(account_id, "grok")

    assert calls == ["check_valid"]
    assert valid is True
    assert result["valid"] is True
    with Session(engine) as session:
        state = session.get(AccountStateModel, account_id)
        subscription = session.get(AccountSubscriptionModel, account_id)
    assert state.account_status == "valid"
    assert subscription.subscription_status == "subscribed"
    assert subscription.subscription_plan == "super"


@pytest.mark.parametrize(
    ("web_status", "expected_valid", "expected_plan", "error_code"),
    [
        ("valid", True, "heavy", ""),
        ("invalid", False, "heavy", "credential_rejected"),
    ],
)
def test_real_grok_web_check_persists_normalized_state_without_changing_oauth(
    monkeypatch,
    web_status,
    expected_valid,
    expected_plan,
    error_code,
):
    from platforms.grok import account_status as grok_account_status
    from platforms.grok import plugin as grok_plugin

    old_checked_at = datetime(2020, 1, 1, tzinfo=timezone.utc)

    account = AccountsRepository().create(
        platform="grok",
        email=f"grok-{web_status}@example.com",
        password="secret",
        credentials={"data": {"sso": "sso-token", "sso_rw": "rw-token"}},
        oauth={"access_token": "access-token", "refresh_token": "refresh-token"},
        state={"account_status": "valid"},
        subscription={"subscription_status": "subscribed", "subscription_plan": "heavy"},
    )
    with Session(engine) as session:
        state = session.get(AccountStateModel, account.id)
        state.checked_at = old_checked_at
        session.commit()

    class FakeGrokWebStatusClient:
        def __init__(self, **kwargs):
            assert kwargs == {}

        def check(self, _sso):
            return grok_account_status.WebCheck(status=web_status, plan="unknown", error_code=error_code)

    monkeypatch.setattr(grok_plugin, "GrokWebStatusClient", FakeGrokWebStatusClient)
    assert platform_runtime.get("grok") is grok_plugin.GrokPlatform

    valid, result = _run_single_account_check(account.id, "grok")

    with Session(engine) as session:
        state = session.get(AccountStateModel, account.id)
        subscription = session.get(AccountSubscriptionModel, account.id)
        oauth = session.get(AccountOAuthCredentialModel, account.id)

    assert result["valid"] is expected_valid
    assert valid is expected_valid
    assert state.account_status == ("valid" if expected_valid else "invalid")
    assert state.checked_at != old_checked_at
    assert subscription.subscription_status == "subscribed"
    assert subscription.subscription_plan == expected_plan
    assert oauth.access_token == "access-token"
    assert oauth.refresh_token == "refresh-token"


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

    monkeypatch.setattr(platform_runtime, "get", lambda _platform: OutcomePlatform)
    task = TaskCommandsService().create_account_check_task("grok", selected_ids)

    TaskExecutionService().execute_task(task["task_id"])

    stored = TasksQueryService().get_task(task["task_id"])
    assert calls == selected_emails
    assert "unselected@example.com" not in calls
    assert stored is not None
    assert stored["status"] == TASK_STATUS_SUCCEEDED
    assert stored["progress_detail"] == {
        "current": len(selected_ids),
        "total": len(selected_ids),
    }
    assert stored["error_count"] == 1
    assert stored["success"] == 2
    assert stored["result"]["data"] == {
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

    monkeypatch.setattr(platform_runtime, "get", lambda _platform: FailingPlatform)
    task = TaskCommandsService().create_account_check_task("grok", account_ids)

    TaskExecutionService().execute_task(task["task_id"])

    stored = TasksQueryService().get_task(task["task_id"])
    assert stored is not None
    assert stored["status"] == TASK_STATUS_FAILED
    assert stored["result"]["data"] == {
        "valid": 0,
        "invalid": 0,
        "error": 2,
    }
