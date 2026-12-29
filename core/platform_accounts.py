from __future__ import annotations

from typing import Any

from sqlmodel import Session, select

from core.base_platform import Account as PlatformAccount
from core.base_platform import AccountStatus
from core.db import AccountModel, AccountCredentialModel, AccountOAuthCredentialModel, AccountProviderResourceModel, AccountStateModel, AccountSubscriptionModel


PLATFORM_TOKEN_KEY_PRIORITY: dict[str, list[str]] = {
    "cursor": ["session_token"],
    "chatgpt": ["access_token", "session_token"],
    "kiro": ["access_token", "session_token"],
    "trae": ["token", "access_token"],
    "blink": ["firebase_refresh_token", "refresh_token", "access_token", "session_token"],
    "windsurf": ["session_token", "auth_token"],
}


def _load_graph(session: Session, model: AccountModel) -> dict[str, Any]:
    account_id = int(model.id or 0)
    state = session.get(AccountStateModel, account_id)
    sub = session.get(AccountSubscriptionModel, account_id)
    credentials = session.get(AccountCredentialModel, account_id)
    oauth = session.get(AccountOAuthCredentialModel, account_id)
    resources = session.exec(select(AccountProviderResourceModel).where(AccountProviderResourceModel.account_id == account_id)).all()
    data = credentials.get_data() if credentials else {}
    if oauth:
        data.update(oauth.get_extra())
        data.update({key: value for key, value in {"access_token": oauth.access_token, "refresh_token": oauth.refresh_token}.items() if value})
    extra = model.get_extra()
    overview = sub.get_usage() if sub else {}
    if sub:
        overview.update(plan=sub.subscription_plan, expires_at=sub.expires_at)
    return {"state": state, "subscription": sub, "credential_data": data, "provider_resources": resources, "overview": overview, "account_status": state.account_status if state else ""}


def _platform_credentials(graph: dict[str, Any]) -> list[dict[str, Any]]:
    return [{"key": key, "value": value, "credential_type": "token" if key.endswith("token") else "secret"} for key, value in dict(graph.get("credential_data") or {}).items()]


def _credential_value(graph: dict[str, Any], *keys: str) -> str:
    credentials = _platform_credentials(graph)
    for key in keys:
        for item in credentials:
            if item.get("key") == key and item.get("value") not in (None, ""):
                return str(item["value"])
    return ""


def resolve_primary_token(model: AccountModel, graph: dict[str, Any] | None = None) -> str:
    graph = graph or {}
    priority = PLATFORM_TOKEN_KEY_PRIORITY.get(
        model.platform,
        ["access_token", "session_token", "token"],
    )
    token = _credential_value(graph, *priority)
    if token:
        return token
    for item in _platform_credentials(graph):
        if item.get("credential_type") == "token" and item.get("value") not in (None, ""):
            return str(item["value"])
    return ""


def _overview_value(graph: dict[str, Any], key: str, default: Any = "") -> Any:
    overview = graph.get("overview")
    if isinstance(overview, dict) and key in overview:
        return overview.get(key)
    return default


def build_platform_extra(model: AccountModel, graph: dict[str, Any] | None = None) -> dict[str, Any]:
    graph = graph or {}
    extra = model.get_extra()
    overview = graph.get("overview")
    if isinstance(overview, dict) and overview:
        extra["account_overview"] = overview
        subscription = graph.get("subscription")
        if subscription and subscription.expires_at:
            extra["expires_at"] = subscription.expires_at.isoformat()
    provider_resources = [
        {"provider_type": row.provider_type, "provider_key": row.provider_key, "resource_id": row.resource_id, "resource_value": row.resource_value, "credentials": row.get_credentials()}
        for row in graph.get("provider_resources", [])
    ]
    if provider_resources:
        extra["provider_resources"] = provider_resources
    for item in _platform_credentials(graph):
        key = str(item.get("key") or "")
        value = item.get("value")
        if key and value not in (None, ""):
            extra[key] = value
    if model.platform == "kiro":
        for key in ("access_token", "refresh_token", "client_id", "client_secret"):
            if key in extra:
                first, second = key.split("_")
                extra[first + second.title()] = extra[key]
    return extra


def build_platform_account(session: Session, model: AccountModel) -> PlatformAccount:
    graph = _load_graph(session, model)
    try:
        status = AccountStatus.TRIAL if graph.get("subscription") and graph["subscription"].subscription_status == "trial" else AccountStatus.SUBSCRIBED if graph.get("subscription") and graph["subscription"].subscription_status == "subscribed" else AccountStatus.REGISTERED
    except ValueError:
        status = AccountStatus.REGISTERED
    account = PlatformAccount(
        platform=model.platform,
        email=model.email,
        password=model.password,
        user_id=str(model.get_extra().get("user_id") or ""),
        region=str(model.get_extra().get("region") or ""),
        token=resolve_primary_token(model, graph),
        status=status,
        trial_end_time=int(graph["subscription"].expires_at.timestamp()) if graph.get("subscription") and graph["subscription"].expires_at else 0,
        extra=build_platform_extra(model, graph),
    )
    account.token = resolve_primary_token(model, graph)
    return account
