"""OpenBlockLabs 平台插件"""
import random
import string

from core.schemas import Account, AccountStatus
from platforms.base import BasePlatform
from platforms.operations import CheckResult, PlatformEnvProtocol
from platforms.registration import RegistrationEnvProtocol, RegistrationResult
from platforms import register


@register
class OpenBlockLabsPlatform(BasePlatform):
    name = "openblocklabs"
    display_name = "OpenBlockLabs"
    version = "1.0.0"
    allowed_plans = ("unknown",)
    supported_executors = ["protocol", "headless", "headed"]
    supported_identity_modes = ["mailbox", "oauth_browser"]
    supported_oauth_providers = ["google", "microsoft"]
    oauth_executors = ("protocol", "headed")

    def default_password(self) -> str:
        return ""

    def _map_openblocklabs_result(self, result: dict) -> RegistrationResult:
        return RegistrationResult(
            email=result["email"],
            password=result.get("password", ""),
            token=result.get("wos_session", ""),
            status=AccountStatus.REGISTERED,
            extra={"wos_session": result.get("wos_session", "")},
        )

    def register_protocol(self, env: RegistrationEnvProtocol) -> RegistrationResult:
        from platforms.openblocklabs.core import OpenBlockLabsRegister, _rand_password

        otp_callback = env.otp_callback()
        client = OpenBlockLabsRegister(proxy=env.proxy)
        client.log = env.log
        email = env.email
        first_name = "".join(random.choices(string.ascii_lowercase, k=5)).capitalize()
        last_name = "".join(random.choices(string.ascii_lowercase, k=5)).capitalize()
        password = env.password or _rand_password()

        if not client.step1_initiate_signup():
            raise RuntimeError("initiate_signup failed")
        if not client.step2_get_signup_page():
            raise RuntimeError("get_signup_page failed")
        if not client.step3_submit_signup(email, first_name, last_name):
            raise RuntimeError("submit_signup failed")
        if not client.step4_get_password_page():
            raise RuntimeError("get_password_page failed")

        pending_token = client.step5_submit_password(email, password, first_name, last_name)
        if pending_token is None:
            raise RuntimeError("submit_password failed (email may already be registered)")
        if not client.step6_get_email_verification_page():
            raise RuntimeError("get_email_verification_page failed")

        if not otp_callback:
            raise RuntimeError("otp_callback is required")
        otp = otp_callback()
        if not otp:
            raise RuntimeError("OTP timeout")

        auth_code = client.step7_submit_otp(email, otp, pending_token)
        if not auth_code:
            raise RuntimeError("submit_otp failed / no auth_code")
        session_token = client.step8_exchange_callback(auth_code)
        if not session_token:
            raise RuntimeError("exchange_callback failed / no wos-session")

        client.step9_create_personal_org()
        env.log(f"注册成功: {email}")
        return self._map_openblocklabs_result({"email": email, "password": password, "wos_session": session_token})

    def register_browser(self, env: RegistrationEnvProtocol) -> RegistrationResult:
        from platforms.openblocklabs.browser_register import OpenBlockLabsBrowserRegister

        worker = OpenBlockLabsBrowserRegister(
            headless=env.headless,
            proxy=env.proxy,
            otp_callback=env.otp_callback(),
            log_fn=env.log,
        )
        result = worker.run(email=env.email or "", password=env.password or "")
        return self._map_openblocklabs_result(result)

    def register_oauth(self, env: RegistrationEnvProtocol) -> RegistrationResult:
        from platforms.openblocklabs.browser_oauth import register_with_browser_oauth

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
        return self._map_openblocklabs_result(result)

    def check_valid(self, account: Account, env: PlatformEnvProtocol) -> CheckResult:
        return CheckResult(valid=bool(account.extra.get("wos_session")))
