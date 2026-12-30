from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Callable

from sqlmodel import Session

from core.base_mailbox import BaseMailbox
from core.base_platform import Account, BasePlatform, OAuthWorker, RegisterConfig
from core.db import AccountModel, AccountCredentialModel, AccountOAuthCredentialModel, AccountSubscriptionModel, engine
from core.platform_accounts import build_platform_account
from core.registry import get, list_platforms, load_all
from core.schemas import (
    ActionExecutionResult,
    ActionParameter,
    PlatformAction,
    PlatformCapabilities,
    PlatformDescriptor,
    RefreshedTokens,
)

from infrastructure import provider_factory


PERSISTED_ACTION_DATA_KEYS = {
    "access_token",
    "refresh_token",
    "session_token",
    "id_token",
    "api_key",
    "client_id",
    "client_secret",
    "workspace_id",
    "accessToken",
    "refreshToken",
    "sessionToken",
    "idToken",
    "clientId",
    "clientSecret",
    "workspaceId",
    "account_id",
    "accountId",
    "org_id",
    "orgId",
    "auth_token",
    "authToken",
}

STATEFUL_ACTION_IDS = {"get_account_state", "switch_account", "query_state", "switch_desktop"}
CASHIER_URL_ACTION_IDS = {
    "payment_link",
    "payment_link_browser",
    "generate_trial_link",
    "generate_trial_link_browser",
    "get_cashier_url",
    "generate_checkout_link",
    "generate_link",
    "generate_link_browser",
}


def _utcnow_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _extract_action_url(data: dict[str, Any]) -> str:
    for key in ("cashier_url", "url", "checkout_url"):
        value = str(data.get(key, "") or "").strip()
        if value:
            return value
    return ""


def _build_account_overview(platform: str, data: dict[str, Any]) -> dict[str, Any] | None:
    if not isinstance(data, dict):
        return None

    overview: dict[str, Any] = {
        "platform": platform,
        "checked_at": _utcnow_iso(),
        "chips": [],
    }
    if "valid" in data:
        overview["valid"] = bool(data.get("valid"))
        overview["chips"].append("有效" if data.get("valid") else "失效")

    actual_email = ""
    if isinstance(data.get("remote_user"), dict):
        actual_email = str(data["remote_user"].get("email", "") or "")
    elif isinstance(data.get("portal_user"), dict):
        actual_email = str(data["portal_user"].get("email", "") or "")
    if actual_email:
        overview["actual_email"] = actual_email

    if "trial_eligible" in data:
        overview["trial_eligible"] = data.get("trial_eligible")
        overview["chips"].append("可试用" if data.get("trial_eligible") else "不可试用")
    if data.get("trial_length_days"):
        overview["trial_length_days"] = data.get("trial_length_days")
        overview["chips"].append(f"{data['trial_length_days']}天试用")
    if "has_valid_payment_method" in data:
        overview["has_valid_payment_method"] = data.get("has_valid_payment_method")
        overview["chips"].append("已绑卡" if data.get("has_valid_payment_method") else "未绑卡")

    for key in (
        "remaining_credits",
        "usage_total",
        "plan_credits",
        "next_reset_at",
        "days_until_reset",
        "prompt_credits_limit",
        "flow_action_credits_limit",
        "prompt_remaining_percent",
        "flow_action_remaining_percent",
    ):
        if data.get(key) not in (None, ""):
            overview[key] = data.get(key)
    if isinstance(data.get("usage_breakdowns"), list):
        overview["usage_breakdowns"] = data.get("usage_breakdowns")
        for item in data.get("usage_breakdowns") or []:
            if not isinstance(item, dict):
                continue
            label = item.get("display_name") or item.get("resource_type") or "usage"
            remaining = item.get("remaining_usage")
            limit = item.get("usage_limit")
            chip = f"{label}"
            if remaining not in (None, ""):
                chip += f" 剩{remaining}"
            if limit not in (None, ""):
                chip += f" / {limit}"
            overview["chips"].append(chip)

    usage_summary = data.get("usage_summary") or {}
    if platform == "cursor" and isinstance(usage_summary.get("models"), dict):
        usage_models = []
        for model_name, info in usage_summary["models"].items():
            if not isinstance(info, dict):
                continue
            usage_models.append({
                "model": model_name,
                "num_requests": info.get("num_requests"),
                "num_requests_total": info.get("num_requests_total"),
                "num_tokens": info.get("num_tokens"),
                "remaining_requests": info.get("remaining_requests"),
                "remaining_tokens": info.get("remaining_tokens"),
            })
            chip = f"{model_name} {info.get('num_requests', 0)}次"
            if info.get("remaining_requests") is not None:
                chip += f" / 剩{info['remaining_requests']}"
            overview["chips"].append(chip)
        if usage_models:
            overview["usage_models"] = usage_models

    if platform == "kiro" and isinstance(usage_summary, dict):
        if usage_summary.get("next_reset_at"):
            overview["next_reset_at"] = usage_summary.get("next_reset_at")
        if usage_summary.get("days_until_reset") is not None:
            overview["days_until_reset"] = usage_summary.get("days_until_reset")
            overview["chips"].append(f"重置 {usage_summary.get('days_until_reset')} 天")
        breakdowns = []
        for item in usage_summary.get("breakdowns") or []:
            if not isinstance(item, dict):
                continue
            breakdowns.append({
                "display_name": item.get("display_name"),
                "current_usage": item.get("current_usage"),
                "usage_limit": item.get("usage_limit"),
                "remaining_usage": item.get("remaining_usage"),
                "trial_status": item.get("trial_status"),
                "trial_expiry": item.get("trial_expiry"),
                "trial_remaining_usage": item.get("trial_remaining_usage"),
            })
            label = item.get("display_name") or item.get("resource_type") or "usage"
            chip = f"{label} {item.get('current_usage', 0)}/{item.get('usage_limit', '-')}"
            if item.get("trial_status"):
                chip += f" · {item['trial_status']}"
            overview["chips"].append(chip)
        if breakdowns:
            overview["usage_breakdowns"] = breakdowns

    if isinstance(data.get("local_app_account"), dict):
        overview["local_matches_target"] = bool(data["local_app_account"].get("matches_target"))
        if data["local_app_account"].get("matches_target"):
            overview["chips"].append("当前")

    if isinstance(data.get("desktop_app_state"), dict):
        desktop_state = data["desktop_app_state"]
        overview["desktop_app_state"] = {
            "app_name": desktop_state.get("app_name"),
            "running": bool(desktop_state.get("running")),
            "ready": bool(desktop_state.get("ready")),
            "configured": bool(desktop_state.get("configured")),
            "installed": bool(desktop_state.get("installed")),
            "status_label": desktop_state.get("status_label", ""),
            "ready_label": desktop_state.get("ready_label", ""),
        }

    if data.get("quota_note"):
        overview["quota_note"] = data.get("quota_note")

    overview["chips"] = [chip for chip in overview["chips"] if chip]
    return overview if len(overview) > 2 else None


class PlatformRuntime:
    @staticmethod
    def registration_config(**kwargs) -> RegisterConfig:
        return RegisterConfig(
            **kwargs,
            captcha_factory=provider_factory.create_captcha_solver,
            captcha_configured=provider_factory.has_captcha_configured,
            captcha_keys=provider_factory.enabled_captcha_keys,
            phone_callbacks=provider_factory.build_phone_callbacks,
            vision_providers=provider_factory.list_enabled_vision_providers,
            proxy_pool=provider_factory.proxy_pool,
        )

    def create_registration_platform(
        self, platform: str, config: RegisterConfig, *, mailbox: BaseMailbox | None,
    ) -> BasePlatform:
        return get(platform)(config=config, mailbox=mailbox)

    def on_registered(self, account: Account, log: Callable[[str], None]) -> None:
        get(account.platform).on_registered(account, log)

    def export_cpa(self, platform: str, credentials: dict) -> dict:
        load_all()
        return get(platform).export_cpa(credentials)

    def create_oauth_worker(self, platform: str, log: Callable[[str], None], proxy: str | None) -> OAuthWorker:
        load_all()
        return get(platform).create_oauth_worker(log, proxy)

    def check_validity(self, account: Account) -> tuple[bool, dict]:
        plugin = get(account.platform)(config=self.registration_config())
        valid = plugin.check_valid(account)
        overview = getattr(plugin, "get_last_check_overview", None)
        return valid, (overview() or {}) if overview else {}

    def refresh_tokens(self, account: Account, *, for_cpa: bool = False) -> RefreshedTokens | None:
        plugin = get(account.platform)(config=self.registration_config())
        return plugin.refresh_lifecycle_tokens(account, for_cpa=for_cpa)

    def refresh_and_sync_cpa(self, account: Account, tokens: RefreshedTokens) -> tuple[str, str]:
        plugin = get(account.platform)(config=self.registration_config())
        return plugin.refresh_and_sync_cpa(account, tokens)

    def list_platforms(self) -> list[PlatformDescriptor]:
        load_all()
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
        load_all()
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
        """List platform's declared capabilities."""
        load_all()
        platform_cls = get(platform)
        return platform_cls.get_platform_capabilities()

    def get_desktop_state(self, platform: str) -> dict[str, Any]:
        load_all()
        platform_cls = get(platform)
        instance = platform_cls(config=self.registration_config())
        return instance.get_desktop_state() or {"available": False}

    def execute_action(self, platform: str, account_id: int, action_id: str, params: dict[str, Any]) -> ActionExecutionResult:
        load_all()
        with Session(engine) as session:
            model = session.get(AccountModel, account_id)
            if not model or model.platform != platform:
                return ActionExecutionResult(ok=False, error="账号不存在")

            platform_cls = get(platform)
            instance = platform_cls(config=self.registration_config())
            account = build_platform_account(session, model)
            try:
                result: dict[str, Any] = instance.execute_action(action_id, account, params)
            except NotImplementedError as exc:
                return ActionExecutionResult(ok=False, data={"error_type": "not_supported"}, error=str(exc))
            except Exception as exc:
                return ActionExecutionResult(ok=False, error=str(exc))

            if result.get("ok") and isinstance(result.get("data"), dict):
                data = result["data"]
                plan_candidate = data.get("plan")
                needs_save = False
                credential_updates = {
                    key: value
                    for key, value in data.items()
                    if key in PERSISTED_ACTION_DATA_KEYS and value not in (None, "")
                }
                summary_updates: dict[str, Any] = {}
                if action_id in STATEFUL_ACTION_IDS:
                    account_summary = _build_account_overview(platform, data)
                    if account_summary:
                        summary_updates.update(account_summary)
                        needs_save = True
                action_url = _extract_action_url(data)
                if credential_updates:
                    needs_save = True
                if plan_candidate not in (None, ""):
                    needs_save = True
                if credential_updates:
                    keys = {"access_token", "refresh_token", "id_token", "client_id", "client_secret", "firebase_refresh_token"}
                    oauth_data = {key: credential_updates.pop(key) for key in list(credential_updates) if key in keys}
                    if oauth_data:
                        oauth = session.get(AccountOAuthCredentialModel, model.id) or AccountOAuthCredentialModel(account_id=model.id)
                        oauth.access_token = str(oauth_data.pop("access_token", oauth.access_token) or "")
                        oauth.refresh_token = str(oauth_data.pop("refresh_token", oauth.refresh_token) or "")
                        oauth.set_extra({**oauth.get_extra(), **oauth_data})
                        model.account_type = "with_credentials"
                        session.add(oauth)
                    if credential_updates:
                        credentials = session.get(AccountCredentialModel, model.id) or AccountCredentialModel(account_id=model.id)
                        credentials.set_data({**credentials.get_data(), **credential_updates})
                        model.account_type = "with_credentials"
                        session.add(credentials)
                if plan_candidate not in (None, "") or summary_updates:
                    subscription = session.get(AccountSubscriptionModel, model.id) or AccountSubscriptionModel(account_id=model.id, subscription_status="free")
                    subscription.subscription_plan = str(plan_candidate or summary_updates.get("plan") or subscription.subscription_plan)
                    session.add(subscription)
                if needs_save:
                    session.add(model)
                    session.commit()
            return ActionExecutionResult(
                ok=bool(result.get("ok")),
                data=result.get("data"),
                error=str(result.get("error", "")),
            )
