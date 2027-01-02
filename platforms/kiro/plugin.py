"""Kiro 平台插件 - 基于 AWS Builder ID 注册"""
from typing import Any

from platforms.registration import RegistrationEnvProtocol, RegistrationResult
from core.schemas import Account, AccountStatus
from platforms.base import BasePlatform
from platforms.operations import ActionResult, ActionSpec, CheckResult, PlatformEnvProtocol, build_account_overview
from platforms import register


@register
class KiroPlatform(BasePlatform):
    name = "kiro"
    display_name = "Kiro"
    version = "1.0.0"
    allowed_plans = ("unknown",)
    supported_executors = ["protocol", "headless", "headed"]
    supported_identity_modes = ["mailbox"]
    oauth_headless_requires_reuse = True
    protocol_captcha_order = ("2captcha", "capsolver", "auto")
    unsupported_action_error = "未知操作: {action_id}"

    def default_password(self) -> str:
        return ""

    def _map_kiro_result(self, result: dict, *, oauth_provider: str = "") -> RegistrationResult:
        return RegistrationResult(
            email=result["email"],
            password=result.get("password", ""),
            token=result.get("accessToken", ""),
            status=AccountStatus.REGISTERED,
            extra={
                "name": result.get("name", ""),
                "accessToken": result.get("accessToken", ""),
                "sessionToken": result.get("sessionToken", ""),
                "csrfToken": result.get("csrfToken", ""),
                "oauthProvider": oauth_provider or result.get("oauthProvider", ""),
                "clientId": result.get("clientId", ""),
                "clientSecret": result.get("clientSecret", ""),
                "refreshToken": result.get("refreshToken", ""),
            },
        )

    def register_protocol(self, env: RegistrationEnvProtocol) -> RegistrationResult:
        from platforms.kiro.protocol_mailbox import KiroProtocolMailboxWorker

        otp_timeout = env.timeout("otp_timeout", default=120)
        otp_callback = env.otp_callback(timeout=otp_timeout)
        worker = KiroProtocolMailboxWorker(proxy=env.proxy, tag="KIRO", log_fn=env.log)
        result = worker.run(
            email=env.email,
            password=env.password,
            name=env.extra.get("name", "Kiro User"),
            mail_token=getattr(env.identity.mailbox_account, "external_id", "") or None,
            otp_timeout=otp_timeout,
            otp_callback=otp_callback,
        )
        return self._map_kiro_result(result)

    def register_browser(self, env: RegistrationEnvProtocol) -> RegistrationResult:
        from platforms.kiro.browser_register import KiroBrowserRegister

        worker = KiroBrowserRegister(
            headless=env.headless,
            proxy=env.proxy,
            otp_callback=env.otp_callback(),
            log_fn=env.log,
        )
        result = worker.run(email=env.email or "", password=env.password or "")
        return self._map_kiro_result(result, oauth_provider=env.oauth_provider)

    def register_oauth(self, env: RegistrationEnvProtocol) -> RegistrationResult:
        from platforms.kiro.browser_oauth import register_with_browser_oauth

        result = register_with_browser_oauth(
            proxy=env.proxy,
            oauth_provider=env.oauth_provider,
            email_hint=env.email,
            timeout=env.timeout("browser_oauth_timeout", "manual_oauth_timeout", default=300),
            log_fn=env.log,
            headless=env.headless,
            chrome_user_data_dir=env.chrome_user_data_dir,
            chrome_cdp_url=env.chrome_cdp_url,
        )
        return self._map_kiro_result(result, oauth_provider=env.oauth_provider)

    def check_valid(self, account: Account, env: PlatformEnvProtocol) -> CheckResult:
        """通过 refreshToken 检测账号是否有效"""
        extra = account.extra or {}
        refresh_token = extra.get("refreshToken", "")
        if not refresh_token:
            return CheckResult(valid=bool(extra.get("accessToken", "") or account.token))
        try:
            from platforms.kiro.core import refresh_kiro_token
            ok, _ = refresh_kiro_token(
                refresh_token,
                extra.get("clientId", ""),
                extra.get("clientSecret", ""),
            )
            return CheckResult(valid=ok)
        except Exception:
            return CheckResult(valid=False)

    def _refresh_token(self, account: Account, params: dict[str, Any], env: PlatformEnvProtocol) -> ActionResult:
        from platforms.kiro.core import refresh_kiro_token

        extra = account.extra or {}
        refresh_token = extra.get("refreshToken", "")
        client_id = extra.get("clientId", "")
        client_secret = extra.get("clientSecret", "")

        ok, result = refresh_kiro_token(refresh_token, client_id, client_secret)
        if not ok:
            return ActionResult(ok=False, error=str(result.get("error", "刷新失败")))

        new_access = result["accessToken"]
        new_refresh = result.get("refreshToken", refresh_token)
        data = {
            "access_token": new_access,
            "accessToken": new_access,
            "refreshToken": new_refresh,
        }
        return ActionResult(
            ok=True,
            data=data,
            credentials={key: data[key] for key in ("accessToken", "refreshToken") if data[key] not in (None, "")},
            oauth_tokens={"access_token": new_access} if new_access not in (None, "") else {},
        )

    def _get_account_state(self, account: Account, params: dict[str, Any], env: PlatformEnvProtocol) -> ActionResult:
        from platforms.kiro.core import get_kiro_portal_state, refresh_kiro_token, summarize_kiro_usage

        extra = account.extra or {}
        refresh_token = extra.get("refreshToken", "")
        client_id = extra.get("clientId", "")
        client_secret = extra.get("clientSecret", "")
        session_token = extra.get("sessionToken", "")
        profile_arn = extra.get("profileArn", "")
        refresh_state = {"ok": False, "message": "当前账号未提供 refreshToken/clientId/clientSecret，无法执行远端刷新校验"}
        access_token = extra.get("accessToken", "") or account.token
        if refresh_token and client_id and client_secret:
            ok, result = refresh_kiro_token(refresh_token, client_id, client_secret)
            if ok:
                access_token = result["accessToken"]
                refresh_state = {"ok": True, "expiresIn": result.get("expiresIn", 0)}
            else:
                refresh_state = {"ok": False, "message": result.get("error", "刷新失败")}
        portal_state = get_kiro_portal_state(access_token, session_token, profile_arn=profile_arn) or {}
        usage_summary = summarize_kiro_usage(portal_state)
        data = {
            "access_token": access_token,
            "accessToken": access_token,
            "remote_validation": refresh_state,
            "portal_user": portal_state.get("user_info", {}),
            "usage_limits": portal_state.get("usage_limits", {}),
            "available_subscription_plans": portal_state.get("available_subscription_plans", {}),
            "usage_summary": usage_summary,
            "portal_session": {
                "has_session_token": bool(session_token),
                "user_id": portal_state.get("user_id", ""),
                "profile_arn": portal_state.get("profile_arn", profile_arn),
                "available": portal_state.get("available", False),
                "error": portal_state.get("error", ""),
            },
            "quota_note": "Kiro 可通过 Web Portal 查询订阅、试用与 credits 用量，但依赖 sessionToken 浏览器会话；若缺少会话则只能返回 token 刷新校验结果。",
        }
        overview = build_account_overview("kiro", data)
        if overview is not None and isinstance(usage_summary, dict):
            if usage_summary.get("next_reset_at"):
                overview["next_reset_at"] = usage_summary["next_reset_at"]
            if usage_summary.get("days_until_reset") is not None:
                overview["days_until_reset"] = usage_summary["days_until_reset"]
                overview["chips"].append(f"重置 {usage_summary['days_until_reset']} 天")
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

        return ActionResult(
            ok=True,
            data=data,
            credentials={"accessToken": access_token} if access_token not in (None, "") else {},
            oauth_tokens={"access_token": access_token} if access_token not in (None, "") else {},
            overview=overview,
        )

    actions: tuple[ActionSpec, ...] = (
        ActionSpec("refresh_token", "刷新 Token", _refresh_token),
        ActionSpec("get_account_state", "查询账号状态/额度提示", _get_account_state, aliases=("query_state",)),
    )

    @classmethod
    def get_platform_capabilities(cls) -> list[str]:
        # The capabilities endpoint exposes the historical ID when an action has one.
        return [action.aliases[0] if action.aliases else action.id for action in cls.actions]
