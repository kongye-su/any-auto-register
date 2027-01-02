"""anything.com 平台插件。"""
from __future__ import annotations

from typing import Any

from core.schemas import Account, AccountStatus
from platforms.base import BasePlatform
from platforms.operations import ActionResult, ActionSpec, CheckResult, PlatformEnvProtocol, build_account_overview
from platforms.registration import RegistrationEnvProtocol, RegistrationResult
from platforms import register
from platforms.anything.core import (
    ANYTHING_BASE,
    ANYTHING_CHECKOUT_LOOKUPS,
    ANYTHING_DEFAULT_REFERRAL_CODE,
    AnythingClient,
    load_anything_account_state,
)


def _status_from_overview(overview: dict) -> AccountStatus:
    plan_state = str((overview or {}).get("plan_state") or "").strip().lower()
    if plan_state == "subscribed":
        return AccountStatus.SUBSCRIBED
    return AccountStatus.REGISTERED


@register
class AnythingPlatform(BasePlatform):
    name = "anything"
    display_name = "Anything"
    version = "1.0.0"
    allowed_plans = ("unknown",)
    supported_executors = ["protocol"]
    supported_identity_modes = ["mailbox"]
    supported_oauth_providers = []
    unsupported_action_error = "未知操作: {action_id}"

    def default_password(self) -> str:
        return ""

    def _map_anything_result(self, result: dict) -> RegistrationResult:
        overview = dict(result.get("account_overview") or {})
        return RegistrationResult(
            email=result["email"],
            password="",
            user_id=result.get("user_id", ""),
            token=result.get("refresh_token") or result.get("access_token", ""),
            status=_status_from_overview(overview),
            extra={
                "access_token": result.get("access_token", ""),
                "refresh_token": result.get("refresh_token", ""),
                "user_id": result.get("user_id", ""),
                "email": result.get("email", ""),
                "organization_id": result.get("organization_id", ""),
                "project_group_id": result.get("project_group_id", ""),
                "cashier_url": result.get("cashier_url", ""),
                "usage": result.get("usage", {}),
                "account_overview": overview,
                "signup_payload": result.get("signup_payload", {}),
            },
        )

    def register_protocol(self, env: RegistrationEnvProtocol) -> RegistrationResult:
        from platforms.anything.protocol_mailbox import AnythingProtocolMailboxWorker

        link_callback = env.link_callback(
            keyword="anything",
            wait_message="等待 Anything 魔法链接邮件...",
            success_label="魔法链接",
        )
        worker = AnythingProtocolMailboxWorker(proxy=env.proxy, log_fn=env.log)
        extra = env.extra
        result = worker.run(
            email=env.email,
            link_callback=link_callback,
            referral_code=str(extra.get("anything_referral_code", ANYTHING_DEFAULT_REFERRAL_CODE) or ""),
            language=str(extra.get("anything_language", "zh-CN") or "zh-CN"),
            post_login_redirect=extra.get("anything_post_login_redirect"),
        )
        return self._map_anything_result(result)

    @staticmethod
    def _load_state(account: Account, env: PlatformEnvProtocol, *, force_refresh: bool = False) -> dict:
        return load_anything_account_state(
            account,
            proxy=env.proxy,
            log_fn=env.log,
            force_refresh=force_refresh,
        )

    def check_valid(self, account: Account, env: PlatformEnvProtocol) -> CheckResult:
        try:
            state = self._load_state(account, env)
        except Exception:
            return CheckResult(valid=False)
        return CheckResult(valid=bool((state.get("summary") or {}).get("valid")))

    def _get_account_state(self, account: Account, params: dict[str, Any], env: PlatformEnvProtocol) -> ActionResult:
        data = self._load_state(account, env).get("summary", {})
        return ActionResult(
            ok=True,
            data=data,
            plan=data.get("plan", ""),
            overview=build_account_overview("anything", data),
        )

    def _generate_checkout_link(self, account: Account, params: dict[str, Any], env: PlatformEnvProtocol) -> ActionResult:
        state = self._load_state(account, env, force_refresh=True)
        summary = dict(state.get("summary") or {})
        organization_id = str(summary.get("organization_id") or "").strip()
        if not organization_id:
            return ActionResult(ok=False, error="未获取到 organization_id，无法生成 Anything 支付链接")

        lookup = str(params.get("lookup") or ANYTHING_CHECKOUT_LOOKUPS.get("pro_20_monthly") or "").strip()
        if not lookup:
            return ActionResult(ok=False, error="未提供 checkout lookup")

        client = AnythingClient(proxy=env.proxy, log_fn=env.log)
        checkout = client.create_checkout_session_with_lookup(
            access_token=str(state.get("access_token") or ""),
            organization_id=organization_id,
            lookup=lookup,
            redirect_url=str(params.get("redirect_url") or ANYTHING_BASE).strip() or ANYTHING_BASE,
            referral=str(params.get("referral") or ""),
        )
        return ActionResult(ok=True, data={
            "url": checkout["url"],
            "cashier_url": checkout["url"],
            "lookup": checkout["lookup"],
            "organization_id": organization_id,
            "account_state": summary,
            "message": "Anything 支付链接已生成",
        })

    actions: tuple[ActionSpec, ...] = (
        ActionSpec("get_account_state", "查询账号状态", _get_account_state, aliases=("get_user_info",)),
        ActionSpec(
            "generate_checkout_link", "生成支付链接", _generate_checkout_link,
            aliases=("payment_link", "get_cashier_url"),
        ),
    )
