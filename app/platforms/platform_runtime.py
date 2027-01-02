from __future__ import annotations

from typing import Any, Callable

from sqlmodel import Session

from db.config_store import config_store
from db.database import AccountModel, AccountCredentialModel, AccountOAuthCredentialModel, AccountSubscriptionModel, engine
from db.platform_accounts import build_platform_account
from core.schemas import (
    Account,
    ActionExecutionResult,
    ActionParameter,
    PlatformAction,
    PlatformCapabilities,
    PlatformDescriptor,
    RefreshedTokens,
)
from platforms.base import OAuthWorker, operation_platform
from platforms import get, list_platforms

from app.platforms.platform_env import PlatformEnv


class PlatformRuntime:
    def ensure_platform(self, platform: str) -> None:
        get(platform)

    def resolve_registration_executor(self, platform: str, executor_type: str) -> str:
        return get(platform).resolve_executor_type(executor_type, print)

    def on_registered(self, account: Account, log: Callable[[str], None]) -> None:
        get(account.platform).on_registered(account, log, config=config_store.get_all())

    def export_cpa(self, platform: str, credentials: dict) -> dict:
        return get(platform).export_cpa(credentials)

    def create_oauth_worker(self, platform: str, log: Callable[[str], None], proxy: str | None) -> OAuthWorker:
        plugin = operation_platform(get(platform))
        with PlatformEnv(log_fn=log, proxy=proxy) as env:
            return plugin.create_oauth_worker(env)

    def check_validity(self, account: Account) -> tuple[bool, dict]:
        platform_cls = get(account.platform)
        plugin = operation_platform(platform_cls)
        with PlatformEnv(protocol_captcha_order=getattr(platform_cls, "protocol_captcha_order", ())) as env:
            result = plugin.check_valid(account, env)
        return result.valid, dict(result.overview or {})

    def refresh_tokens(self, account: Account, *, for_cpa: bool = False) -> RefreshedTokens | None:
        platform_cls = get(account.platform)
        plugin = operation_platform(platform_cls)
        with PlatformEnv(protocol_captcha_order=platform_cls.protocol_captcha_order) as env:
            return plugin.refresh_lifecycle_tokens(account, env, for_cpa=for_cpa)

    def refresh_and_sync_cpa(self, account: Account, tokens: RefreshedTokens) -> tuple[str, str]:
        platform_cls = get(account.platform)
        plugin = operation_platform(platform_cls)
        with PlatformEnv(protocol_captcha_order=platform_cls.protocol_captcha_order) as env:
            return plugin.refresh_and_sync_cpa(account, tokens, env)

    def list_platforms(self) -> list[PlatformDescriptor]:
        descriptors: list[PlatformDescriptor] = []
        for item in list_platforms():
            descriptors.append(
                PlatformDescriptor(
                    name=item["name"],
                    display_name=item["display_name"],
                    version=item["version"],
                    allowed_plans=list(item.get("allowed_plans") or ["unknown"]),
                    capabilities=PlatformCapabilities(
                        supported_executors=list(item.get("supported_executors", [])),
                        supported_identity_modes=list(item.get("supported_identity_modes", [])),
                        supported_oauth_providers=list(item.get("supported_oauth_providers", [])),
                    ),
                )
            )
        return descriptors

    def list_actions(self, platform: str) -> list[PlatformAction]:
        platform_cls = get(platform)
        actions = []
        for item in platform_cls.get_platform_actions():
            params = [
                ActionParameter(
                    key=str(param.get("key", "")),
                    label=str(param.get("label", "")),
                    type=str(param.get("type", "text")),
                    options=list(param.get("options", []) or []),
                )
                for param in item.get("params", [])
            ]
            actions.append(
                PlatformAction(
                    id=str(item.get("id", "")),
                    label=str(item.get("label", "")),
                    params=params,
                    sync=bool(item.get("sync", False)),
                )
            )
        return actions

    def list_capabilities(self, platform: str) -> list[str]:
        platform_cls = get(platform)
        legacy = getattr(platform_cls, "get_platform_capabilities", None)
        return legacy() if legacy is not None else [spec.id for spec in platform_cls.actions]

    def execute_action(
        self, platform: str, account_id: int, action_id: str, params: dict[str, Any], *,
        proxy: str | None = None,
        extra: dict[str, Any] | None = None,
        executor_type: str = "protocol",
        captcha_solver: str = "auto",
        log_fn: Callable[[str], None] | None = None,
    ) -> ActionExecutionResult:
        with Session(engine) as session:
            model = session.get(AccountModel, account_id)
            if not model or model.platform != platform:
                return ActionExecutionResult(ok=False, error="账号不存在")

            platform_cls = get(platform)
            account = build_platform_account(session, model)
            try:
                plugin = operation_platform(platform_cls)
                with PlatformEnv(
                    proxy=proxy, extra=extra, executor_type=executor_type, captcha_solver=captcha_solver,
                    log_fn=log_fn, protocol_captcha_order=platform_cls.protocol_captcha_order,
                ) as env:
                    result = plugin.execute_action(action_id, account, params, env)
            except NotImplementedError as exc:
                return ActionExecutionResult(ok=False, data={"error_type": "not_supported"}, error=str(exc))
            except Exception as exc:
                return ActionExecutionResult(ok=False, error=str(exc))

            if result.ok:
                if result.oauth_tokens:
                    oauth_data = dict(result.oauth_tokens)
                    oauth = session.get(AccountOAuthCredentialModel, model.id) or AccountOAuthCredentialModel(account_id=model.id)
                    oauth.access_token = str(oauth_data.pop("access_token", oauth.access_token) or "")
                    oauth.refresh_token = str(oauth_data.pop("refresh_token", oauth.refresh_token) or "")
                    oauth.set_extra({**oauth.get_extra(), **oauth_data})
                    session.add(oauth)
                if result.credentials:
                    credentials = session.get(AccountCredentialModel, model.id) or AccountCredentialModel(account_id=model.id)
                    credentials.set_data({**credentials.get_data(), **result.credentials})
                    session.add(credentials)
                if result.oauth_tokens or result.credentials:
                    model.account_type = "with_credentials"
                if result.plan or result.overview:
                    subscription = session.get(AccountSubscriptionModel, model.id) or AccountSubscriptionModel(account_id=model.id, subscription_status="free")
                    subscription.subscription_plan = str(result.plan or (result.overview or {}).get("plan") or subscription.subscription_plan)
                    session.add(subscription)
                if result.credentials or result.oauth_tokens or result.plan or result.overview:
                    session.add(model)
                    session.commit()
            return ActionExecutionResult(ok=result.ok, data=result.data, error=result.error)
