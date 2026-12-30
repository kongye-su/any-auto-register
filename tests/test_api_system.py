from types import SimpleNamespace

import pytest

from application.system import SystemService
from infrastructure import system_runtime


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
