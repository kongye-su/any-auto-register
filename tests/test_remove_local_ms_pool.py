from __future__ import annotations

from types import SimpleNamespace

from db.provider_definitions_repository import ProviderDefinitionsRepository
from platforms.github.plugin import GithubPlatform
from providers import list_registered


def test_local_ms_pool_is_not_registered_or_seeded(client):
    assert "local_ms_pool" not in list_registered("mailbox")

    repository = ProviderDefinitionsRepository()
    repository.ensure_seeded()
    keys = {item.provider_key for item in repository.list_by_type("mailbox")}
    assert "local_ms_pool" not in keys

    response = client.get("/api/config/options")
    assert response.status_code == 200
    mailbox_providers = response.json()["mailbox_providers"]
    assert "local_ms_pool" not in {item["value"] for item in mailbox_providers}


def test_github_browser_preflight_prefers_outlook_email_api(monkeypatch):
    logs = []
    platform = GithubPlatform()
    env = SimpleNamespace(
        executor_type="headless", headless=True, extra={"mail_provider": "other_mailbox"},
        proxy=None, email="user@example.test", password="password", log=logs.append,
        otp_callback=lambda **_kwargs: None, get_config_all=dict,
    )
    monkeypatch.setattr(
        "platforms.github.browser_register.GithubBrowserRegister",
        lambda **_kwargs: SimpleNamespace(run=lambda **kwargs: kwargs),
    )

    platform.register_browser(env)
    assert len(logs) == 1
    assert "outlook_email_api" in logs[0]
    assert "local_ms_pool" not in logs[0]

    logs.clear()
    env.extra["mail_provider"] = "outlook_email_api"
    platform.register_browser(env)
    assert logs == []
