"""Cursor 平台插件"""
from typing import Any

from platforms.registration import RegistrationEnvProtocol, RegistrationResult
from core.schemas import Account, AccountStatus
from platforms.base import BasePlatform
from platforms.operations import ActionResult, ActionSpec, CheckResult, PlatformEnvProtocol, build_account_overview
from platforms.cursor.core import UA, CURSOR
from platforms import register


@register
class CursorPlatform(BasePlatform):
    name = "cursor"
    display_name = "Cursor"
    version = "1.0.0"
    allowed_plans = ("unknown",)
    supported_executors = ["protocol", "headless", "headed"]
    supported_identity_modes = ["mailbox"]
    oauth_headless_requires_reuse = True
    protocol_captcha_order = ("2captcha", "capsolver", "auto")
    unsupported_action_error = "未知操作: {action_id}"

    def default_password(self) -> None:
        return None

    def _map_mailbox_result(self, result: dict) -> RegistrationResult:
        return RegistrationResult(
            email=result["email"],
            password=result.get("password", ""),
            token=result.get("token", ""),
            status=AccountStatus.REGISTERED,
        )

    def register_protocol(self, env: RegistrationEnvProtocol) -> RegistrationResult:
        from platforms.cursor.core import CursorRegister, _rand_password

        captcha = env.get_captcha()
        otp_callback = env.otp_callback()
        client = CursorRegister(proxy=env.proxy, log_fn=env.log)
        email = env.email
        password = env.password or _rand_password()
        env.log(f"邮箱: {email}")
        env.log("Step1: 获取 session...")
        state_encoded, _ = client.step1_get_session()
        env.log("Step2: 提交邮箱...")
        client.step2_submit_email(email, state_encoded)
        env.log("Step3: 提交密码 + Turnstile...")
        client.step3_submit_password(password, email, state_encoded, captcha)
        env.log("等待 OTP 邮件...")
        otp = otp_callback() if otp_callback else input("OTP: ")
        if not otp:
            raise RuntimeError("未获取到验证码")
        env.log(f"验证码: {otp}")
        env.log("Step4: 提交 OTP...")
        auth_code = client.step4_submit_otp(otp, email, state_encoded)
        env.log("Step5: 获取 Token...")
        token = client.step5_get_token(auth_code, state_encoded)
        return RegistrationResult(email=email, password=password, token=token, status=AccountStatus.REGISTERED)

    def register_browser(self, env: RegistrationEnvProtocol) -> RegistrationResult:
        from platforms.cursor.browser_register import CursorBrowserRegister

        worker = CursorBrowserRegister(
            captcha=env.get_captcha(),
            headless=env.headless,
            proxy=env.proxy,
            otp_callback=env.otp_callback(wait_message="等待 Cursor 邮箱验证码..."),
            phone_callback=env.phone_callback(),
            log_fn=env.log,
        )
        result = worker.run(email=env.email, password=env.password or "")
        return self._map_mailbox_result(result)

    def check_valid(self, account: Account, env: PlatformEnvProtocol) -> CheckResult:
        from curl_cffi import requests as curl_req
        try:
            r = curl_req.get(
                f"{CURSOR}/api/auth/me",
                headers={"Cookie": f"WorkosCursorSessionToken={account.token}",
                         "user-agent": UA},
                impersonate="chrome124", timeout=15,
            )
            return CheckResult(valid=r.status_code == 200)
        except Exception:
            return CheckResult(valid=False)

    def _get_account_state(self, account: Account, params: dict[str, Any], env: PlatformEnvProtocol) -> ActionResult:
        from platforms.cursor.core import (
            get_cursor_billing_info,
            get_cursor_usage,
            get_cursor_user_info,
            has_cursor_valid_payment_method,
            summarize_cursor_usage,
        )

        token = account.token
        if not token:
            return ActionResult(ok=False, error="账号缺少 token")

        user_info = get_cursor_user_info(token)
        if not user_info:
            return ActionResult(ok=False, error="获取用户信息失败")

        billing_info = get_cursor_billing_info(token) or {}
        has_payment_method = has_cursor_valid_payment_method(token)
        usage_info = get_cursor_usage(token, user_info.get("sub", "")) or {}
        usage_summary = summarize_cursor_usage(usage_info)
        data = {
            "valid": True,
            "remote_user": user_info,
            "billing_info": billing_info,
            "has_valid_payment_method": has_payment_method,
            "trial_eligible": billing_info.get("trialEligible"),
            "trial_length_days": billing_info.get("trialLengthDays"),
            "membership_type": billing_info.get("membershipType") or billing_info.get("individualMembershipType", ""),
            "usage_info": usage_info,
            "usage_summary": usage_summary,
            "quota_note": "Cursor 可查询 usage，但部分账号只返回已用量；maxRequestUsage/maxTokenUsage 可能为空，无法保证总能计算剩余额度。",
        }
        overview = build_account_overview("cursor", data)
        models = (usage_summary or {}).get("models")
        if overview is not None and isinstance(models, dict):
            usage_models = []
            for model_name, info in models.items():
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
        return ActionResult(ok=True, data=data, overview=overview)

    def _generate_trial_link(self, account: Account, params: dict[str, Any], env: PlatformEnvProtocol) -> ActionResult:
        from platforms.cursor.core import generate_cursor_checkout_link, get_cursor_billing_info

        token = account.token
        if not token:
            return ActionResult(ok=False, error="账号缺少 token")

        billing_info = get_cursor_billing_info(token) or {}
        checkout_url = generate_cursor_checkout_link(
            token,
            tier="pro",
            allow_trial=True,
            allow_automatic_payment=False,
            yearly=False,
        )
        if not checkout_url:
            return ActionResult(ok=False, error="生成 7 天 Pro 链接失败")
        return ActionResult(ok=True, data={
            "url": checkout_url,
            "message": "7 天 Cursor Pro 试用链接已生成",
            "billing_info": billing_info,
            "trial_eligible": billing_info.get("trialEligible"),
            "trial_length_days": billing_info.get("trialLengthDays"),
        })

    actions: tuple[ActionSpec, ...] = (
        ActionSpec(
            "get_account_state", "查询账号状态/额度提示", _get_account_state,
            aliases=("query_state", "get_user_info"),
        ),
        ActionSpec("generate_trial_link", "生成 7 天 Pro 链接", _generate_trial_link, aliases=("generate_link",)),
    )

    @classmethod
    def get_platform_capabilities(cls) -> list[str]:
        # The capabilities endpoint exposes the first historical alias for these actions.
        return [action.aliases[0] for action in cls.actions]
