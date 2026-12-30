from types import SimpleNamespace

import pytest

from application.system import SystemService
from infrastructure import system_runtime
from providers import registry
from providers.captcha import solver_manager
from providers.captcha.local_solver import LocalSolverCaptcha


@pytest.mark.parametrize(("current", "latest", "has_update"), [
    ("dev", "1.0.0", True),
    ("1.9.0", "1.10.0", True),
    ("1.0.0-rc.2", "1.0.0-rc.10", True),
    ("1.0.0-rc.10", "1.0.0", True),
    ("1.0.0", "1.0.0-rc.10", False),
    ("1.0.0+abc", "1.0.0+def", False),
])
def test_system_version_precedence(current, latest, has_update):
    runtime = SimpleNamespace(current_version=lambda: current, latest_release=lambda: {"tag": latest})
    assert SystemService(runtime).get_version()["has_update"] is has_update


def test_version_endpoint_reuses_release_until_cache_expires(client, monkeypatch):
    from api.system import service

    monkeypatch.setattr(service, "runtime", system_runtime.SystemRuntime())
    monkeypatch.setattr(system_runtime, "__version__", "1.0.0")
    calls = []

    def fetch(*args, **kwargs):
        calls.append((args, kwargs))
        return SimpleNamespace(status_code=200, json=lambda: {"tag_name": "v1.2.0", "body": "x" * 2100})

    monkeypatch.setattr(system_runtime, "requests", SimpleNamespace(get=fetch))
    now = 0.0
    monkeypatch.setattr(system_runtime, "time", SimpleNamespace(monotonic=lambda: now))
    first = client.get("/api/version").json()
    assert first["current"] == "1.0.0"
    assert first["latest"]["tag"] == "1.2.0"
    assert len(first["latest"]["body"]) == 2000
    assert first["has_update"] is True
    now = 599
    assert client.get("/api/version").json() == first
    assert len(calls) == 1
    now = 600
    assert client.get("/api/version").json() == first
    assert len(calls) == 2


def test_solver_autostart_is_opt_in_and_applies_on_next_startup(client, monkeypatch):
    from core.config_store import config_store

    starts = []
    monkeypatch.setattr(solver_manager, "startup", starts.append)
    monkeypatch.setattr(solver_manager, "is_running", lambda: False)

    registry.startup_all(autostart_solver=config_store.get(solver_manager.AUTOSTART_KEY) == "true")
    assert starts == [False]
    assert client.get("/api/solver/status").json() == {"running": False, "autostart": False}
    assert client.patch("/api/solver/settings", json={"autostart": True}).json() == {"autostart": True}
    assert starts == [False]
    assert client.get("/api/solver/status").json() == {"running": False, "autostart": True}
    registry.startup_all(autostart_solver=config_store.get(solver_manager.AUTOSTART_KEY) == "true")
    assert starts == [False, True]


def test_local_solver_starts_on_demand_and_leaves_external_solver_alone(monkeypatch):
    starts = []

    def start():
        starts.append(True)
        return True

    monkeypatch.setattr(solver_manager, "start", start)
    LocalSolverCaptcha("http://solver.example.test:8889").ensure_ready()
    assert starts == []
    solver = LocalSolverCaptcha()
    assert solver.solver_url == solver_manager.SOLVER_URL
    solver.ensure_ready()
    assert starts == [True]


def test_solver_startup_timeout_reaps_child(monkeypatch):
    now = iter([0, 0, 31])
    stopped = []
    child = SimpleNamespace(poll=lambda: None)
    monkeypatch.setattr(solver_manager, "_shutdown", SimpleNamespace(is_set=lambda: False, wait=lambda _: False))
    monkeypatch.setattr(solver_manager, "is_running", lambda: False)
    monkeypatch.setattr(solver_manager, "_fetch_camoufox", lambda: None)
    monkeypatch.setattr(solver_manager, "_spawn", lambda *args, **kwargs: child)
    monkeypatch.setattr(solver_manager, "_terminate", stopped.append)
    monkeypatch.setattr(solver_manager, "time", SimpleNamespace(monotonic=lambda: next(now)))
    monkeypatch.setattr(solver_manager, "_last_error", "")
    monkeypatch.setattr(solver_manager, "_failures", 0)

    assert solver_manager.start() is False
    assert stopped == [child]
    assert solver_manager.get_status()["last_error"] == "Solver startup timed out"
