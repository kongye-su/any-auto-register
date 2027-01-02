"""Kiro 平台插件 - 基于 AWS Builder ID 注册"""
from platforms.registration import RegistrationEnvProtocol, RegistrationResult
from core.schemas import Account, AccountStatus
from platforms.base import BasePlatform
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

    # Declarative capabilities
    capabilities = [
        "refresh_token",    # Refresh token
        "query_state",      # Query account state/quota
    ]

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

    def check_valid(self, account: Account) -> bool:
        """通过 refreshToken 检测账号是否有效"""
        extra = account.extra or {}
        refresh_token = extra.get("refreshToken", "")
        if not refresh_token:
            return bool(extra.get("accessToken", "") or account.token)
        try:
            from platforms.kiro.core import refresh_kiro_token
            ok, _ = refresh_kiro_token(
                refresh_token,
                extra.get("clientId", ""),
                extra.get("clientSecret", ""),
            )
            return ok
        except Exception:
            return False

    @classmethod
    def get_platform_actions(cls) -> list:
        return [
            {"id": "refresh_token", "label": "刷新 Token", "params": []},
            {"id": "get_account_state", "label": "查询账号状态/额度提示", "params": []},
        ]

    def execute_action(self, action_id: str, account: Account, params: dict) -> dict:
        extra = account.extra or {}

        if action_id == "refresh_token":
            from platforms.kiro.core import refresh_kiro_token

            refresh_token = extra.get("refreshToken", "")
            client_id = extra.get("clientId", "")
            client_secret = extra.get("clientSecret", "")

            ok, result = refresh_kiro_token(refresh_token, client_id, client_secret)
            if ok:
                new_access = result["accessToken"]
                new_refresh = result.get("refreshToken", refresh_token)
                return {
                    "ok": True,
                    "data": {
                        "access_token": new_access,
                        "accessToken": new_access,
                        "refreshToken": new_refresh,
                    },
                }
            return {"ok": False, "error": result.get("error", "刷新失败")}

        elif action_id in {"get_account_state", "query_state"}:
            from platforms.kiro.core import (
                get_kiro_portal_state,
                refresh_kiro_token,
                summarize_kiro_usage,
            )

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
            return {
                "ok": True,
                "data": {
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
                },
            }

        raise NotImplementedError(f"未知操作: {action_id}")
