"""Trae.ai 平台插件"""
from typing import Any

from platforms.registration import RegistrationEnvProtocol, RegistrationResult
from core.schemas import Account, AccountStatus
from platforms.base import BasePlatform
from platforms.operations import ActionResult, ActionSpec, CheckResult, PlatformEnvProtocol
from platforms import register


@register
class TraePlatform(BasePlatform):
    name = "trae"
    display_name = "Trae.ai"
    version = "1.0.0"
    allowed_plans = ("unknown",)
    supported_executors = ["protocol", "headless", "headed"]
    supported_identity_modes = ["mailbox", "oauth_browser"]
    supported_oauth_providers = ["google", "microsoft"]
    oauth_executors = ("protocol", "headed")
    unsupported_action_error = "未知操作: {action_id}"

    def default_password(self) -> str:
        return ""

    def _map_trae_result(self, result: dict) -> RegistrationResult:
        return RegistrationResult(
            email=result["email"],
            password=result.get("password", ""),
            user_id=result.get("user_id", ""),
            token=result.get("token", ""),
            region=result.get("region", ""),
            status=AccountStatus.REGISTERED,
            extra={
                "cashier_url": result.get("cashier_url", ""),
                "ai_pay_host": result.get("ai_pay_host", ""),
                "final_url": result.get("final_url", ""),
            },
        )

    def register_protocol(self, env: RegistrationEnvProtocol) -> RegistrationResult:
        from platforms.trae.core import TraeRegister, _rand_password

        otp_callback = env.otp_callback()
        client = TraeRegister(executor=env.get_executor(), log_fn=env.log)
        email = env.email
        password = env.password or _rand_password()
        client.step1_region()
        client.step2_send_code(email)
        otp = otp_callback() if otp_callback else input("OTP: ")
        if not otp:
            raise RuntimeError("未获取到验证码")
        env.log(f"验证码: {otp}")
        user_id = client.step3_register(email, password, otp)
        client.step4_trae_login()
        token = client.step5_get_token()
        result = client.step6_check_login()
        cashier_url = client.step7_create_order(token)
        return self._map_trae_result({
            "email": email,
            "password": password,
            "user_id": user_id,
            "token": token,
            "region": result.get("Region", ""),
            "cashier_url": cashier_url,
            "ai_pay_host": result.get("AIPayHost", ""),
        })

    def register_browser(self, env: RegistrationEnvProtocol) -> RegistrationResult:
        from platforms.trae.browser_register import TraeBrowserRegister

        worker = TraeBrowserRegister(
            headless=env.headless,
            proxy=env.proxy,
            otp_callback=env.otp_callback(),
            log_fn=env.log,
        )
        result = worker.run(email=env.email or "", password=env.password or "")
        return self._map_trae_result(result)

    def register_oauth(self, env: RegistrationEnvProtocol) -> RegistrationResult:
        from platforms.trae.browser_oauth import register_with_browser_oauth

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
        return self._map_trae_result(result)

    def check_valid(self, account: Account, env: PlatformEnvProtocol) -> CheckResult:
        return CheckResult(valid=bool(account.token))

    def _get_user_info(self, account: Account, params: dict[str, Any], env: PlatformEnvProtocol) -> ActionResult:
        from platforms.trae.core import get_trae_user_info

        token = account.token
        if not token:
            return ActionResult(ok=False, error="账号缺少 token")

        user_info = get_trae_user_info(token)
        if not user_info:
            return ActionResult(ok=False, error="获取用户信息失败")

        result = ActionResult(ok=True, data=user_info)
        if isinstance(user_info, dict):
            oauth_keys = {"access_token", "refresh_token", "id_token", "client_id", "client_secret"}
            credential_keys = {
                "session_token", "api_key", "workspace_id", "accessToken", "refreshToken", "sessionToken",
                "idToken", "clientId", "clientSecret", "workspaceId", "account_id", "accountId",
                "org_id", "orgId", "auth_token", "authToken",
            }
            for key, value in user_info.items():
                if value not in (None, ""):
                    if key in oauth_keys:
                        result.oauth_tokens[key] = value
                    elif key in credential_keys:
                        result.credentials[key] = value
            plan = user_info.get("plan")
            if plan:
                result.plan = str(plan)
            elif plan not in (None, ""):
                result.overview = {"plan": ""}
        return result

    def _get_cashier_url(self, account: Account, params: dict[str, Any], env: PlatformEnvProtocol) -> ActionResult:
        from platforms.trae.core import TraeRegister

        if env.executor_type not in self.supported_executors:
            env.executor_type = self.resolve_executor_type("default")
        reg = TraeRegister(executor=env.get_executor())
        # 重新登录刷新 session，再获取新 token 和 cashier_url
        reg.step4_trae_login()
        token = reg.step5_get_token() or account.token
        cashier_url = reg.step7_create_order(token)
        if not cashier_url:
            return ActionResult(ok=False, error="获取升级链接失败，token 可能已过期，请重新注册")
        return ActionResult(ok=True, data={"cashier_url": cashier_url, "message": "请在浏览器中打开升级链接完成 Pro 订阅"})

    actions: tuple[ActionSpec, ...] = (
        ActionSpec("get_user_info", "获取用户信息", _get_user_info),
        ActionSpec("get_cashier_url", "获取升级链接", _get_cashier_url),
    )
