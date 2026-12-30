"""Registration stats dashboard API tests."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from sqlmodel import Session

from core.db import TaskLog, engine
from infrastructure.accounts_repository import AccountsRepository


def test_stats_overview_empty(client):
    resp = client.get("/api/stats/overview")
    assert resp.status_code == 200
    data = resp.json()
    assert data["total_registrations"] == 0
    assert data["success"] == 0
    assert data["failed"] == 0
    assert data["success_rate"] == 0
    assert data["total_accounts"] == 0


def test_stats_by_platform_empty(client):
    resp = client.get("/api/stats/by-platform")
    assert resp.status_code == 200
    assert resp.json() == []


def test_stats_by_day_empty(client):
    resp = client.get("/api/stats/by-day")
    assert resp.status_code == 200
    assert resp.json() == []


def test_stats_by_day_with_platform_filter(client):
    resp = client.get("/api/stats/by-day", params={"days": 7, "platform": "chatgpt"})
    assert resp.status_code == 200
    assert isinstance(resp.json(), list)


def test_stats_by_proxy_empty(client):
    resp = client.get("/api/stats/by-proxy")
    assert resp.status_code == 200
    assert resp.json() == []


def test_stats_by_proxy_with_data(client):
    # Add a proxy first
    client.post("/api/proxies", json={"url": "http://1.2.3.4:8080"})
    resp = client.get("/api/stats/by-proxy")
    assert resp.status_code == 200
    data = resp.json()
    assert len(data) == 1
    assert data[0]["url"] == "http://1.2.3.4:8080"
    assert data[0]["success_rate"] == 0


def test_stats_errors_empty(client):
    resp = client.get("/api/stats/errors")
    assert resp.status_code == 200
    assert resp.json() == []


def test_stats_errors_with_platform_filter(client):
    resp = client.get("/api/stats/errors", params={"days": 7, "platform": "cursor"})
    assert resp.status_code == 200
    assert isinstance(resp.json(), list)


def test_stats_group_task_logs_and_count_account_states(client):
    AccountsRepository().create(platform="chatgpt", email="stats@example.test", password="fixture",
                                state={"account_status": "valid"})
    recent = datetime.now(timezone.utc) - timedelta(hours=1)
    with Session(engine) as session:
        session.add_all([
            TaskLog(platform="chatgpt", email="one@example.test", status="success", created_at=recent),
            TaskLog(platform="chatgpt", email="two@example.test", status="failed", error="timeout", created_at=recent),
            TaskLog(platform="grok", email="other@example.test", status="failed", error="unavailable", created_at=recent),
            TaskLog(platform="chatgpt", email="old@example.test", status="failed", error="old",
                    created_at=recent - timedelta(days=10)),
        ])
        session.commit()

    assert client.get("/api/stats/overview").json() == {
        "total_registrations": 4, "success": 1, "failed": 3, "success_rate": 25.0,
        "total_accounts": 1, "account_distribution": {"valid": 1},
    }
    assert client.get("/api/stats/by-platform").json()[0] == {
        "platform": "chatgpt", "success": 1, "failed": 2, "total": 3, "success_rate": 33.3,
    }
    params = {"days": 7, "platform": "chatgpt"}
    assert client.get("/api/stats/by-day", params=params).json() == [
        {"date": recent.date().isoformat(), "success": 1, "failed": 1, "total": 2, "success_rate": 50.0},
    ]
    assert client.get("/api/stats/errors", params=params).json() == [{"error": "timeout", "count": 1}]
