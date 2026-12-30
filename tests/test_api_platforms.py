"""Platform listing endpoint tests."""
from __future__ import annotations


def test_list_platforms(client):
    resp = client.get("/api/platforms")
    assert resp.status_code == 200
    data = resp.json()
    assert isinstance(data, list)
    names = [p["name"] for p in data]
    # At least the core platforms should be loaded
    assert "chatgpt" in names
    assert "cursor" in names


def test_platform_has_required_fields(client):
    resp = client.get("/api/platforms")
    data = resp.json()
    from platforms.registry import get

    for platform in data:
        assert "name" in platform
        assert "display_name" in platform
        assert "version" in platform
        assert "supported_executors" in platform
        assert isinstance(platform["supported_executors"], list)
        plugin = get(platform["name"])
        assert platform["allowed_plans"] == list(plugin.allowed_plans)
        assert platform["supported_executors"] == list(plugin.supported_executors)
        assert platform["supported_identity_modes"] == list(plugin.supported_identity_modes)
        assert platform["supported_oauth_providers"] == list(plugin.supported_oauth_providers)


def test_platform_plan_normalizer_rejects_undeclared_values():
    from platforms.registry import load_all, normalize_platform_plan

    load_all()

    assert normalize_platform_plan("grok", "unknown") == "unknown"
    assert normalize_platform_plan("grok", "super-grok") == "unknown"
