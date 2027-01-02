"""Cerebras Cloud 平台插件"""
from typing import Any

from core.schemas import Account, AccountStatus
from platforms.base import BasePlatform
from platforms.operations import ActionResult, ActionSpec, CheckResult, PlatformEnvProtocol, build_account_overview
from platforms.registration import RegistrationEnvProtocol, RegistrationResult
from platforms import register


@register
class CerebrasPlatform(BasePlatform):
    name = "cerebras"
    display_name = "Cerebras"
    version = "1.0.0"
    allowed_plans = ("unknown",)
    supported_executors = ["protocol"]
    supported_identity_modes = ["mailbox"]
    supported_oauth_providers = []
    unsupported_action_error = "未知操作: {action_id}"

    def default_password(self) -> str:
        return ""

    def register_protocol(self, env: RegistrationEnvProtocol) -> RegistrationResult:
        from platforms.cerebras.core import CerebrasRegister

        otp_callback = env.otp_callback(wait_message="等待验证码邮件...")
        client = CerebrasRegister(executor=env.get_executor(), log_fn=env.log)
        method_id = client.step1_send_otp(env.email)
        otp = otp_callback() if otp_callback else input("OTP: ")
        if not otp:
            raise RuntimeError("未获取到验证码")
        env.log(f"验证码: {otp}")

        session = client.step2_verify_otp(env.email, otp, method_id)
        api_key = client.step3_get_or_create_api_key()
        env.log(f"API Key: {api_key[:20]}..." if api_key else "未获取到 API Key")
        return RegistrationResult(
            email=env.email,
            password="",
            user_id=session.get("user_id", ""),
            status=AccountStatus.REGISTERED,
            extra={
                "api_key": api_key,
                "session_token": session.get("session_token", ""),
                "session_jwt": session.get("session_jwt", ""),
            },
        )

    def check_valid(self, account: Account, env: PlatformEnvProtocol) -> CheckResult:
        api_key = (account.extra or {}).get("api_key", "")
        if not api_key:
            return CheckResult(valid=False)
        try:
            from platforms.executors.protocol import ProtocolExecutor

            with ProtocolExecutor(proxy=env.proxy) as executor:
                response = executor.get(
                    "https://api.cerebras.ai/v1/models",
                    headers={
                        "authorization": f"Bearer {api_key}",
                        "accept": "application/json",
                    },
                )
            return CheckResult(valid=response.status_code == 200)
        except Exception:
            return CheckResult(valid=False)

    def _get_account_state(self, account: Account, params: dict[str, Any], env: PlatformEnvProtocol) -> ActionResult:
        valid = self.check_valid(account, env).valid
        api_key = (account.extra or {}).get("api_key", "")
        data = {
            "valid": valid,
            "api_key_preview": f"{api_key[:8]}...{api_key[-4:]}" if len(api_key) > 12 else api_key,
        }
        return ActionResult(ok=True, data=data, overview=build_account_overview("cerebras", data))

    actions: tuple[ActionSpec, ...] = (
        ActionSpec("get_account_state", "查询账号状态", _get_account_state),
    )
