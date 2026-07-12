"""Platform-specific account import tests."""
from __future__ import annotations

from application.account_imports import AccountImportService


PLATFORMS = [
    "chatgpt",
    "kiro",
    "cursor",
    "windsurf",
    "anything",
    "blink",
    "cerebras",
    "openblocklabs",
    "tavily",
    "trae",
    "grok",
]


def test_account_import_service_methods_match_platforms():
    service = AccountImportService()
    for platform in PLATFORMS:
        method = getattr(service, f"import_{platform}")
        result = method(["user@example.com password", " ", ""])
        assert result["platform"] == platform
        assert result["created"] == 0
        assert result["status"] == "not_implemented"
        assert result["received_lines"] == 1
        assert "not implemented" in result["message"]


def test_platform_import_routes_registered():
    from main import app

    paths = {getattr(route, "path", "") for route in app.routes}
    for platform in PLATFORMS:
        assert f"/api/accounts/import/{platform}" in paths
    # Legacy generic import route is retained for reference/compat.
    assert "/api/accounts/import" in paths
