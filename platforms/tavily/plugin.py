"""Tavily 平台插件"""
import random
import string

from core.schemas import Account, AccountStatus
from platforms.base import BasePlatform
from platforms.operations import CheckResult, PlatformEnvProtocol
from platforms.registration import RegistrationEnvProtocol, RegistrationResult
from platforms import register


@register
class TavilyPlatform(BasePlatform):
    name = "tavily"
    display_name = "Tavily"
    version = "1.0.0"
    allowed_plans = ("unknown",)
    supported_executors = ["protocol", "headless", "headed"]
    supported_identity_modes = ["mailbox", "oauth_browser"]
    supported_oauth_providers = ["google", "microsoft"]
    oauth_executors = ("headed",)

    def default_password(self) -> str:
        return "".join(random.choices(string.ascii_letters + string.digits + "!@#", k=14))

    def _map_tavily_result(self, result: dict) -> RegistrationResult:
        return RegistrationResult(
            email=result["email"],
            password=result["password"],
            status=AccountStatus.REGISTERED,
            extra={"api_key": result["api_key"]},
        )

    def register_protocol(self, env: RegistrationEnvProtocol) -> RegistrationResult:
        from platforms.tavily.core import TavilyRegister

        captcha = env.get_captcha()
        otp_callback = env.otp_callback(wait_message="等待验证码邮件...")
        client = TavilyRegister(executor=env.get_executor(), captcha=captcha, log_fn=env.log)
        email = env.email
        password = env.password
        state = client.step1_authorize()
        captcha_token = client.step2_solve_captcha()
        challenge_state = client.step3_submit_email(email, state, captcha_token)
        otp = otp_callback() if otp_callback else input("OTP: ")
        if not otp:
            raise RuntimeError("未获取到验证码")
        env.log(f"验证码: {otp}")
        pw_state = client.step4_submit_otp(otp, challenge_state)
        resume_state = client.step5_submit_password(email, password, pw_state)
        api_key = client.step6_resume_and_get_key(resume_state)
        env.log(f"API Key: {api_key[:20]}..." if api_key else "未获取到 API Key")
        return RegistrationResult(
            email=email,
            password=password,
            status=AccountStatus.REGISTERED,
            extra={"api_key": api_key},
        )

    def register_browser(self, env: RegistrationEnvProtocol) -> RegistrationResult:
        from platforms.tavily.browser_register import TavilyBrowserRegister

        worker = TavilyBrowserRegister(
            captcha=env.get_captcha(),
            headless=env.headless,
            proxy=env.proxy,
            otp_callback=env.otp_callback(wait_message="等待验证码邮件..."),
            verification_link_callback=env.link_callback(),
            api_key_timeout=int(env.extra.get("api_key_timeout", 20) or 20),
            log_fn=env.log,
        )
        result = worker.run(email=env.email, password=env.password)
        return self._map_tavily_result(result)

    def register_oauth(self, env: RegistrationEnvProtocol) -> RegistrationResult:
        from platforms.tavily.browser_oauth import register_with_browser_oauth

        result = register_with_browser_oauth(
            proxy=env.proxy,
            oauth_provider=env.oauth_provider,
            email_hint=env.email,
            timeout=int(env.extra.get("browser_oauth_timeout", env.extra.get("manual_oauth_timeout", 300)) or 300),
            log_fn=env.log,
            chrome_user_data_dir=env.chrome_user_data_dir,
            chrome_cdp_url=env.chrome_cdp_url,
        )
        return self._map_tavily_result(result)

    def check_valid(self, account: Account, env: PlatformEnvProtocol) -> CheckResult:
        api_key = account.extra.get("api_key", "")
        if not api_key:
            return CheckResult(valid=False)
        import requests
        try:
            r = requests.post("https://api.tavily.com/search",
                              json={"api_key": api_key, "query": "test", "max_results": 1},
                              timeout=10)
            return CheckResult(valid=r.status_code != 401)
        except Exception:
            return CheckResult(valid=False)
