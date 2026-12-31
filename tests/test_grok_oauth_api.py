from __future__ import annotations

import threading
import time

import pytest
from sqlmodel import Session

from app.accounts.grok_oauth import GrokOAuthTaskService
from app.tasks.task_commands import TaskCommandsService
from app.tasks.task_handlers import oauth
from app.tasks.tasks import TaskExecutionService
from app.tasks.tasks_query import TasksQueryService
from core.schemas import TASK_STATUS_CANCELLED, TASK_STATUS_FAILED, TASK_STATUS_SUCCEEDED
from db.tasks_repository import TasksRepository
from db.database import AccountModel, TaskModel, engine


def _create_model(*, platform: str, email: str) -> int:
    with Session(engine) as session:
        model = AccountModel(platform=platform, email=email, password="secret")
        session.add(model)
        session.commit()
        session.refresh(model)
        return int(model.id)


def test_task_service_empty_ids_selects_every_database_grok_account():
    first = _create_model(platform="grok", email="first@example.com")
    _create_model(platform="chatgpt", email="other@example.com")
    second = _create_model(platform="grok", email="second@example.com")
    captured: list[tuple[list[int], str]] = []
    service = GrokOAuthTaskService(
        task_creator=lambda ids, mode, concurrency, use_proxy: captured.append((ids, mode)) or {"task_id": "task-1"},
    )

    result = service.create_oauth_task([], "authorize")

    assert result == {"task_id": "task-1"}
    assert captured == [([first, second], "authorize")]


def test_task_service_filters_explicit_ids_in_query_without_post_validation():
    grok_id = _create_model(platform="grok", email="grok@example.com")
    other_id = _create_model(platform="chatgpt", email="other@example.com")
    captured: list[tuple[list[int], str]] = []
    service = GrokOAuthTaskService(
        task_creator=lambda ids, mode, concurrency, use_proxy: captured.append((ids, mode)) or {"task_id": "task-1"},
    )

    result = service.create_oauth_task([grok_id, other_id, 99999], "refresh")

    assert result == {"task_id": "task-1"}
    assert captured == [([grok_id], "refresh")]


def test_oauth_grok_endpoint_queues_task_with_requested_options(client):
    first = _create_model(platform="grok", email="first@example.com")
    second = _create_model(platform="grok", email="second@example.com")
    response = client.post(
        "/api/platforms/grok/oauth-tasks",
        json={
            "ids": [second, first],
            "mode": "refresh",
            "concurrency": 3,
            "use_proxy": True,
        },
    )

    assert response.status_code == 202
    task = response.json()
    assert task["platform"] == "grok"
    assert task["progress_detail"]["total"] == 2
    with Session(engine) as session:
        assert session.get(TaskModel, task["task_id"]).get_payload() == {
            "account_ids": [first, second],
            "mode": "refresh",
            "concurrency": 3,
            "use_proxy": True,
        }


def test_legacy_oauth_route_removed(client):
    assert client.post("/api/oauth/grok", json={"ids": []}).status_code in {404, 405}


def test_oauth_grok_endpoint_rejects_invalid_mode(client):
    response = client.post("/api/platforms/grok/oauth-tasks", json={"ids": [], "mode": "replace"})

    assert response.status_code == 422


def test_oauth_grok_endpoint_rejects_out_of_range_concurrency(client):
    for concurrency in (0, 6):
        response = client.post(
            "/api/platforms/grok/oauth-tasks",
            json={"ids": [], "mode": "authorize", "concurrency": concurrency},
        )

        assert response.status_code == 422


def test_oauth_task_persists_execution_options():
    task = TaskCommandsService().create_oauth_task(
        "grok",
        [4, 2],
        "authorize",
        concurrency=3,
        use_proxy=True,
    )

    with Session(engine) as session:
        stored = session.get(TaskModel, task["task_id"])
        assert stored is not None
        assert stored.platform == "grok"
        assert stored.get_payload() == {
            "account_ids": [4, 2],
            "mode": "authorize",
            "concurrency": 3,
            "use_proxy": True,
        }


class FakeOAuthService:
    def process_account(
        self,
        account,
        *,
        mode: str,
        log_fn,
        proxy=None,
        proxy_resolver=None,
    ):
        assert mode == "refresh"
        if account.email.startswith("authorize"):
            return {"action": "authorized"}
        if account.email.startswith("refresh"):
            return {"action": "refreshed"}
        if account.email.startswith("skip"):
            return {"action": "skipped"}
        raise RuntimeError("expected failure")


def test_oauth_task_uses_generic_type_and_persists_result_counts(monkeypatch):
    account_ids = [
        _create_model(platform="grok", email="authorize@example.com"),
        _create_model(platform="grok", email="refresh@example.com"),
        _create_model(platform="grok", email="skip@example.com"),
        _create_model(platform="grok", email="fail@example.com"),
    ]
    monkeypatch.setattr(oauth, "GrokOAuthService", FakeOAuthService)
    task = TaskCommandsService().create_oauth_task("grok", account_ids, "refresh")

    assert task["type"] == "oauth"
    assert task["platform"] == "grok"

    with Session(engine) as session:
        row = session.get(TaskModel, task["task_id"])
        row.set_payload({**row.get_payload(), "platform": "ignored"})
        session.commit()

    TaskExecutionService().execute_task(task["task_id"])

    stored = TasksQueryService().get_task(task["task_id"])
    assert stored["status"] == TASK_STATUS_SUCCEEDED
    assert stored["success"] == 3
    assert stored["error_count"] == 1
    assert stored["result"]["data"] == {
        "authorized": 1,
        "refreshed": 1,
        "skipped": 1,
        "failed": 1,
    }


def test_oauth_task_locks_each_account_once():
    task = TaskCommandsService().create_oauth_task("grok", [3, 1, 3], "refresh")
    execution = TaskExecutionService()
    assert execution.claim_next_task(
        running_platform_counts={"grok": 1}, busy_account_keys=set(), max_parallel_per_platform=1,
    ) is None
    assert execution.claim_next_task(
        running_platform_counts={}, busy_account_keys={"account:3"}, max_parallel_per_platform=1,
    ) is None
    assert execution.claim_next_task(
        running_platform_counts={}, busy_account_keys=set(), max_parallel_per_platform=1,
    ) == {"id": task["task_id"], "platform": "grok", "account_keys": ["account:1", "account:3"]}


def test_oauth_task_cancelled_after_claim_never_starts(monkeypatch):
    def unexpected_service():
        pytest.fail("a cancelled task must not start OAuth processing")

    monkeypatch.setattr(oauth, "GrokOAuthService", unexpected_service)
    commands = TaskCommandsService()
    execution = TaskExecutionService()
    task_id = commands.create_oauth_task("grok", [1], "authorize")["task_id"]
    assert execution.claim_next_task(
        running_platform_counts={}, busy_account_keys=set(), max_parallel_per_platform=1,
    )["id"] == task_id

    commands.cancel_task(task_id)
    execution.execute_task(task_id)

    task = TasksQueryService().get_task(task_id)
    assert task["status"] == TASK_STATUS_CANCELLED
    events = TasksRepository().list_task_events(task_id)
    assert len(events) == 3
    assert events[-1].get_detail()["status"] == TASK_STATUS_CANCELLED


def test_oauth_task_fails_when_every_account_fails(monkeypatch):
    account_id = _create_model(platform="grok", email="fail-only@example.com")
    monkeypatch.setattr(oauth, "GrokOAuthService", FakeOAuthService)
    task = TaskCommandsService().create_oauth_task("grok", [account_id], "refresh")

    TaskExecutionService().execute_task(task["task_id"])

    stored = TasksQueryService().get_task(task["task_id"])
    assert stored["status"] == TASK_STATUS_FAILED
    assert stored["result"]["data"] == {"authorized": 0, "refreshed": 0, "skipped": 0, "failed": 1}


class ConcurrentOAuthService:
    active = 0
    peak = 0
    lock = threading.Lock()
    proxies: list[str | None] = []

    def process_account(
        self,
        account,
        *,
        mode: str,
        log_fn,
        proxy=None,
        proxy_resolver=None,
    ):
        assert mode == "authorize"
        if proxy_resolver is not None:
            proxy = proxy_resolver()
        with self.lock:
            type(self).active += 1
            type(self).peak = max(type(self).peak, type(self).active)
            type(self).proxies.append(proxy)
        try:
            time.sleep(0.05)
            return {"action": "authorized"}
        finally:
            with self.lock:
                type(self).active -= 1


def test_oauth_task_uses_configured_concurrency_and_proxy_pool(monkeypatch):
    account_ids = [
        _create_model(platform="grok", email=f"concurrent-{index}@example.com")
        for index in range(4)
    ]
    ConcurrentOAuthService.active = 0
    ConcurrentOAuthService.peak = 0
    ConcurrentOAuthService.proxies = []
    proxy_successes: list[str] = []
    proxy_failures: list[str] = []
    monkeypatch.setattr(oauth, "GrokOAuthService", ConcurrentOAuthService)
    monkeypatch.setattr(oauth.proxy_pool, "get_next", lambda: "http://proxy.example:8080")
    monkeypatch.setattr(oauth.proxy_pool, "report_success", proxy_successes.append)
    monkeypatch.setattr(oauth.proxy_pool, "report_fail", proxy_failures.append)
    task = TaskCommandsService().create_oauth_task(
        "grok",
        account_ids,
        "authorize",
        concurrency=3,
        use_proxy=True,
    )

    TaskExecutionService().execute_task(task["task_id"])

    stored = TasksQueryService().get_task(task["task_id"])
    assert stored["status"] == TASK_STATUS_SUCCEEDED
    assert ConcurrentOAuthService.peak == 3
    assert ConcurrentOAuthService.proxies == ["http://proxy.example:8080"] * 4
    assert proxy_successes == ["http://proxy.example:8080"] * 4
    assert proxy_failures == []


def test_oauth_task_direct_mode_does_not_read_proxy_pool(monkeypatch):
    account_id = _create_model(platform="grok", email="direct@example.com")
    monkeypatch.setattr(oauth, "GrokOAuthService", ConcurrentOAuthService)
    monkeypatch.setattr(
        oauth.proxy_pool,
        "get_next",
        lambda: (_ for _ in ()).throw(AssertionError("proxy pool should not be used")),
    )
    task = TaskCommandsService().create_oauth_task(
        "grok",
        [account_id],
        "authorize",
        concurrency=2,
        use_proxy=False,
    )

    TaskExecutionService().execute_task(task["task_id"])

    assert TasksQueryService().get_task(task["task_id"])["status"] == TASK_STATUS_SUCCEEDED


def test_oauth_task_proxy_mode_fails_when_proxy_pool_is_empty(monkeypatch):
    account_id = _create_model(platform="grok", email="missing-proxy@example.com")
    monkeypatch.setattr(oauth, "GrokOAuthService", ConcurrentOAuthService)
    monkeypatch.setattr(oauth.proxy_pool, "get_next", lambda: None)
    task = TaskCommandsService().create_oauth_task(
        "grok",
        [account_id],
        "authorize",
        use_proxy=True,
    )

    TaskExecutionService().execute_task(task["task_id"])

    stored = TasksQueryService().get_task(task["task_id"])
    assert stored["status"] == TASK_STATUS_FAILED
    assert stored["result"]["data"] == {
        "authorized": 0,
        "refreshed": 0,
        "skipped": 0,
        "failed": 1,
    }
    assert "代理池中没有可用代理" in stored["result"]["errors"][0]
