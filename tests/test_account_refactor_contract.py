from __future__ import annotations

from sqlmodel import Session, select

from core.db import (
    AccountCredentialModel, AccountModel, AccountOAuthCredentialModel,
    AccountProviderResourceModel, AccountStateModel, AccountSubscriptionModel, engine, save_account,
)
from core.base_platform import Account
from domain.accounts import AccountCreateCommand, AccountUpdateCommand
from infrastructure.accounts_repository import AccountsRepository


def test_save_account_writes_children_only_when_present_and_drops_cashier_url():
    basic = save_account(Account(platform="fixture", email="basic@example.test", password="pw"))
    with Session(engine) as session:
        assert session.get(AccountModel, basic.id).account_type == "account_only"
        for model in (AccountStateModel, AccountSubscriptionModel, AccountCredentialModel, AccountOAuthCredentialModel):
            assert session.get(model, basic.id) is None

    rich = Account(
        platform="fixture", email="rich@example.test", password="pw",
        extra={
            "sso": "sso-cookie", "access_token": "oauth-access", "id_token": "oauth-id",
            "user_id": "user-1", "cashier_url": "https://private.example/checkout",
            "subscription": {"subscription_status": "trial", "subscription_plan": "pro"},
            "provider_resources": [{"provider_type": "mailbox", "provider_key": "duckmail",
                "resource_id": "mail-1", "resource_value": "rich@example.test", "credentials": {"token": "resource-token"}}],
        },
    )
    saved = save_account(rich)
    with Session(engine) as session:
        model = session.get(AccountModel, saved.id)
        assert model.account_type == "with_credentials"
        assert model.get_extra() == {"user_id": "user-1"}
        assert session.get(AccountCredentialModel, saved.id).get_data() == {"sso": "sso-cookie"}
        oauth = session.get(AccountOAuthCredentialModel, saved.id)
        assert oauth.access_token == "oauth-access"
        assert oauth.get_extra() == {"id_token": "oauth-id"}
        assert session.get(AccountSubscriptionModel, saved.id).subscription_status == "trial"
        resource = session.exec(select(AccountProviderResourceModel).where(AccountProviderResourceModel.account_id == saved.id)).one()
        assert resource.provider_key == "duckmail"
        assert resource.get_credentials() == {"token": "resource-token"}


def test_account_and_credential_status_updates_are_orthogonal():
    repository = AccountsRepository()
    account = repository.create(AccountCreateCommand(
        platform="fixture", email="orthogonal@example.test", password="pw",
        state={"account_status": "valid"},
        subscription={"subscription_status": "subscribed"},
        credentials={"data": {"api_key": "key"}, "status": "invalid", "check_error": "rejected"},
        oauth={"access_token": "token", "status": "expired", "check_error": "expired"},
    ))
    repository.update(account.id, AccountUpdateCommand(state={"account_status": "valid"}))
    with Session(engine) as session:
        assert session.get(AccountStateModel, account.id).account_status == "valid"
        assert session.get(AccountCredentialModel, account.id).status == "invalid"
        assert session.get(AccountOAuthCredentialModel, account.id).status == "expired"
        assert session.get(AccountSubscriptionModel, account.id).subscription_status == "subscribed"


def test_config_options_include_dynamic_proxy_providers(client):
    response = client.get("/api/config/options")
    assert response.status_code == 200
    data = response.json()
    keys = {item["value"] for item in data["proxy_providers"]}
    assert {"api_extract", "rotating_gateway"} <= keys
    assert data["proxy_drivers"]
    assert isinstance(data["proxy_settings"], list)


def test_proxy_provider_test_endpoint_uses_selected_driver(client, monkeypatch):
    from providers.proxy.api_extract import ApiExtractProvider

    monkeypatch.setattr(ApiExtractProvider, "get_proxy", lambda self: "http://127.0.0.1:8080")
    response = client.post("/api/provider-settings/test", json={
        "provider_type": "proxy", "provider_key": "api_extract",
        "config": {"proxy_api_url": "https://proxy.example/api"},
    })
    assert response.status_code == 200
    assert response.json()["ok"] is True
    assert response.json()["proxy"] == "http://127.0.0.1:8080"


def test_phase_one_plugins_declare_capabilities_and_override_api_is_removed():
    from platforms.anything.plugin import AnythingPlatform
    from platforms.blink.plugin import BlinkPlatform
    from platforms.cerebras.plugin import CerebrasPlatform
    from platforms.openblocklabs.plugin import OpenBlockLabsPlatform
    from platforms.tavily.plugin import TavilyPlatform
    from platforms.trae.plugin import TraePlatform
    from main import app

    for plugin in (AnythingPlatform, BlinkPlatform, CerebrasPlatform, OpenBlockLabsPlatform, TavilyPlatform, TraePlatform):
        assert isinstance(plugin.supported_executors, list)
        assert isinstance(plugin.supported_identity_modes, list)
        assert isinstance(plugin.supported_oauth_providers, list)
        assert isinstance(plugin.capabilities, list)
    paths = {route.path for route in app.routes if hasattr(route, "path")}
    assert not any(path.endswith("/capabilities") for path in paths)
