from __future__ import annotations

import threading
import time

from sqlmodel import Session

from api import oauth as oauth_api
from application.grok_oauth import GrokOAuthTaskService
from application import tasks
from core.db import AccountModel, TaskModel, engine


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
    wake_calls: list[bool] = []
    service = GrokOAuthTaskService(
        task_creator=lambda ids, mode, concurrency, use_proxy: captured.append((ids, mode)) or {"task_id": "task-1"},
        wake_up=lambda: wake_calls.append(True),
    )

    result = service.create_oauth_task([], "authorize")

    assert result == {"task_id": "task-1"}
    assert captured == [([first, second], "authorize")]
    assert wake_calls == [True]


def test_task_service_filters_explicit_ids_in_query_without_post_validation():
    grok_id = _create_model(platform="grok", email="grok@example.com")
    other_id = _create_model(platform="chatgpt", email="other@example.com")
    captured: list[tuple[list[int], str]] = []
    service = GrokOAuthTaskService(
        task_creator=lambda ids, mode, concurrency, use_proxy: captured.append((ids, mode)) or {"task_id": "task-1"},
        wake_up=lambda: None,
    )

    result = service.create_oauth_task([grok_id, other_id, 99999], "refresh")

    assert result == {"task_id": "task-1"}
    assert captured == [([grok_id], "refresh")]


def test_oauth_grok_endpoint_passes_selection_and_mode(client, monkeypatch):
    calls: list[tuple[list[int], str, int, bool]] = []
    monkeypatch.setattr(
        oauth_api.service,
        "create_oauth_task",
        lambda ids, mode, concurrency, use_proxy: calls.append(
            (ids, mode, concurrency, use_proxy)
        ) or {"task_id": "task-api", "status": "pending"},
    )

    response = client.post(
        "/api/oauth/grok",
        json={
            "ids": [4, 2],
            "mode": "refresh",
            "concurrency": 3,
            "use_proxy": True,
        },
    )

    assert response.status_code == 200
    assert response.json()["task_id"] == "task-api"
    assert calls == [([4, 2], "refresh", 3, True)]


def test_oauth_grok_endpoint_rejects_invalid_mode(client):
    response = client.post("/api/oauth/grok", json={"ids": [], "mode": "replace"})

    assert response.status_code == 422


def test_oauth_grok_endpoint_rejects_out_of_range_concurrency(client):
    for concurrency in (0, 6):
        response = client.post(
            "/api/oauth/grok",
            json={"ids": [], "mode": "authorize", "concurrency": concurrency},
        )

        assert response.status_code == 422


def test_oauth_task_persists_execution_options():
    task = tasks.create_oauth_task(
        "grok",
        [4, 2],
        "authorize",
        concurrency=3,
        use_proxy=True,
    )

    with Session(engine) as session:
        stored = session.get(TaskModel, task["task_id"])
        assert stored is not None
        assert stored.get_payload() == {
            "platform": "grok",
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
    monkeypatch.setattr(tasks, "GrokOAuthService", FakeOAuthService)
    task = tasks.create_oauth_task("grok", account_ids, "refresh")

    assert task["type"] == "oauth"
    assert task["platform"] == "grok"

    tasks.execute_task(task["task_id"])

    stored = tasks.get_task(task["task_id"])
    assert stored["status"] == tasks.TASK_STATUS_SUCCEEDED
    assert stored["success"] == 3
    assert stored["error_count"] == 1
    assert stored["result"]["data"] == {
        "authorized": 1,
        "refreshed": 1,
        "skipped": 1,
        "failed": 1,
    }


def test_oauth_task_locks_each_account_once():
    assert tasks._task_account_keys(
        tasks.TASK_TYPE_OAUTH,
        {"account_ids": [3, 1, 3]},
    ) == ["account:1", "account:3"]


def test_oauth_task_fails_when_every_account_fails(monkeypatch):
    account_id = _create_model(platform="grok", email="fail-only@example.com")
    monkeypatch.setattr(tasks, "GrokOAuthService", FakeOAuthService)
    task = tasks.create_oauth_task("grok", [account_id], "refresh")

    tasks.execute_task(task["task_id"])

    stored = tasks.get_task(task["task_id"])
    assert stored["status"] == tasks.TASK_STATUS_FAILED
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
    monkeypatch.setattr(tasks, "GrokOAuthService", ConcurrentOAuthService)
    monkeypatch.setattr(tasks.proxy_pool, "get_next", lambda: "http://proxy.example:8080")
    monkeypatch.setattr(tasks.proxy_pool, "report_success", proxy_successes.append)
    monkeypatch.setattr(tasks.proxy_pool, "report_fail", proxy_failures.append)
    task = tasks.create_oauth_task(
        "grok",
        account_ids,
        "authorize",
        concurrency=3,
        use_proxy=True,
    )

    tasks.execute_task(task["task_id"])

    stored = tasks.get_task(task["task_id"])
    assert stored["status"] == tasks.TASK_STATUS_SUCCEEDED
    assert ConcurrentOAuthService.peak == 3
    assert ConcurrentOAuthService.proxies == ["http://proxy.example:8080"] * 4
    assert proxy_successes == ["http://proxy.example:8080"] * 4
    assert proxy_failures == []


def test_oauth_task_direct_mode_does_not_read_proxy_pool(monkeypatch):
    account_id = _create_model(platform="grok", email="direct@example.com")
    monkeypatch.setattr(tasks, "GrokOAuthService", ConcurrentOAuthService)
    monkeypatch.setattr(
        tasks.proxy_pool,
        "get_next",
        lambda: (_ for _ in ()).throw(AssertionError("proxy pool should not be used")),
    )
    task = tasks.create_oauth_task(
        "grok",
        [account_id],
        "authorize",
        concurrency=2,
        use_proxy=False,
    )

    tasks.execute_task(task["task_id"])

    assert tasks.get_task(task["task_id"])["status"] == tasks.TASK_STATUS_SUCCEEDED


def test_oauth_task_proxy_mode_fails_when_proxy_pool_is_empty(monkeypatch):
    account_id = _create_model(platform="grok", email="missing-proxy@example.com")
    monkeypatch.setattr(tasks, "GrokOAuthService", ConcurrentOAuthService)
    monkeypatch.setattr(tasks.proxy_pool, "get_next", lambda: None)
    task = tasks.create_oauth_task(
        "grok",
        [account_id],
        "authorize",
        use_proxy=True,
    )

    tasks.execute_task(task["task_id"])

    stored = tasks.get_task(task["task_id"])
    assert stored["status"] == tasks.TASK_STATUS_FAILED
    assert stored["result"]["data"] == {
        "authorized": 0,
        "refreshed": 0,
        "skipped": 0,
        "failed": 1,
    }
    assert "代理池中没有可用代理" in stored["result"]["errors"][0]
