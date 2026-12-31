"""Lifecycle management API tests."""
from __future__ import annotations

from threading import Event
from types import SimpleNamespace

from app.system.lifecycle_worker import LifecycleWorker


def test_lifecycle_status(client):
    resp = client.get("/api/lifecycle/status")
    assert resp.status_code == 200
    data = resp.json()
    assert "running" in data
    assert "check_interval_hours" in data
    assert "refresh_interval_hours" in data
    assert "warning_hours" in data
    assert data["running"] is True


def test_trigger_validity_check_empty(client):
    resp = client.post("/api/lifecycle/validity-checks", json={"platform": "", "limit": 10})
    assert resp.status_code == 200
    data = resp.json()
    assert data["ok"] is True
    assert data["data"]["valid"] == 0
    assert data["data"]["invalid"] == 0


def test_trigger_token_refresh_empty(client):
    resp = client.post("/api/lifecycle/token-refreshes", json={"platform": "", "limit": 10})
    assert resp.status_code == 200
    data = resp.json()
    assert data["ok"] is True
    assert data["data"]["refreshed"] == 0


def test_trigger_expiry_warning_empty(client):
    resp = client.post("/api/lifecycle/trial-warnings", json={"hours": 48})
    assert resp.status_code == 200
    data = resp.json()
    assert data["ok"] is True


def test_trigger_check_with_platform_filter(client):
    resp = client.post("/api/lifecycle/validity-checks", json={"platform": "chatgpt", "limit": 5})
    assert resp.status_code == 200
    assert resp.json()["ok"] is True


def test_lifecycle_switches_apply_immediately_and_persist(client):
    settings = client.get("/api/lifecycle/settings").json()
    assert settings == dict.fromkeys(("enabled", "warning", "check", "refresh", "cpa_sync"), True)

    settings = client.patch("/api/lifecycle/settings", json={"enabled": False, "cpa_sync": False}).json()
    assert settings["warning"] is True
    assert client.get("/api/lifecycle/status").json()["running"] is False
    assert client.get("/api/lifecycle/settings").json() == settings
    assert client.post("/api/lifecycle/trial-warnings", json={"hours": 48}).status_code == 200

    assert client.patch("/api/lifecycle/settings", json={"enabled": True}).json()["cpa_sync"] is False
    assert client.get("/api/lifecycle/status").json()["running"] is True
    assert client.patch("/api/lifecycle/settings", json={"enabled": "false"}).status_code == 422


def test_worker_skips_disabled_jobs_and_runs_them_when_enabled():
    settings = dict(enabled=True, warning=True, check=False, refresh=False, cpa_sync=False)
    warning_entered = Event()
    warning_release = Event()
    check_ran = Event()
    refresh_ran = Event()
    cpa_ran = Event()

    def warn():
        warning_entered.set()
        warning_release.wait(5)

    def update(values):
        settings.update(values)
        return settings.copy()

    worker = LifecycleWorker(SimpleNamespace(
        get_settings=settings.copy, update_settings=update,
        flag_expiring_trials=warn, check_accounts_validity=check_ran.set,
        refresh_expiring_tokens=refresh_ran.set, refresh_and_sync_cpa=cpa_ran.set,
    ), initial_delay=0)
    worker.start()
    try:
        assert warning_entered.wait(2)
        worker.update_settings({"enabled": False})
        assert worker.get_status()["running"] is False
        worker.update_settings({"enabled": True, "check": True, "warning": False})
        assert not check_ran.is_set()
        warning_release.set()
        assert check_ran.wait(2)
        assert not refresh_ran.is_set()
        assert not cpa_ran.is_set()
    finally:
        warning_release.set()
        worker.stop()
