from datetime import datetime, timezone

from core.datetime_utils import ensure_utc_datetime
from core.registration import BrowserRegistrationAdapter, OtpSpec, ProtocolMailboxAdapter, ProtocolOAuthAdapter, RegistrationCapability, RegistrationResult
from core.registration.helpers import resolve_timeout
from core.schemas import Account, AccountStatus
from platforms.base import BasePlatform, RegisterConfig
from platforms.grok.account_status import GrokWebStatusClient
from platforms.grok.errors import TemporaryUpstreamError
from platforms.registry import register
from providers.mailbox.base import BaseMailbox


def _format_grok_cpa_timestamp(value: datetime | str | None) -> str:
    normalized = ensure_utc_datetime(value)
    if normalized is None:
        return ""
    return normalized.replace(microsecond=0).isoformat().replace("+00:00", "Z")


@register
class GrokPlatform(BasePlatform):
    name = "grok"
    display_name = "Grok"
    version = "1.0.0"
    allowed_plans = ("unknown", "basic", "super", "heavy")
    supported_executors = ["protocol", "headless", "headed"]
    supported_identity_modes = ["mailbox", "oauth_browser"]
    supported_oauth_providers = ["google", "x"]
    protocol_captcha_order = ("yescaptcha_api", "twocaptcha_api")

    def __init__(self, config: RegisterConfig = None, mailbox: BaseMailbox = None):
        super().__init__(config)
        self.mailbox = mailbox
        self._last_check_overview: dict = {}

    @classmethod
    def create_oauth_worker(cls, log, proxy, *, config_getter=None, config_setter=None):
        from .protocol_mailbox import GrokProtocolOauthWorker

        return GrokProtocolOauthWorker(
            log_fn=log,
            proxy=proxy,
            config_getter=config_getter,
            config_setter=config_setter,
        )

    @classmethod
    def export_cpa(cls, credentials: dict) -> dict:
        from .protocol_mailbox import (
            GROK_OAUTH_BASE_URL,
            GROK_OAUTH_REDIRECT_URI,
            GROK_OAUTH_TOKEN_URL,
            GROK_OAUTH_VERSION,
            GROK_TOKEN_UA,
        )

        from .protocol_signup.sso import _decode_jwt_payload

        access_token = credentials["access_token"]
        access_payload = _decode_jwt_payload(access_token) or {}
        sub = str(access_payload.get("sub") or access_payload.get("principal_id") or "").strip()
        expires_at = credentials["expires_at"]
        if expires_at is None:
            exp = access_payload.get("exp")
            if isinstance(exp, (int, float)) and exp > 0:
                expires_at = datetime.fromtimestamp(exp, tz=timezone.utc)
        return {
            "type": "xai",
            "auth_kind": "oauth",
            "access_token": access_token,
            "refresh_token": credentials["refresh_token"],
            "token_type": "Bearer",
            "expired": _format_grok_cpa_timestamp(expires_at),
            "last_refresh": _format_grok_cpa_timestamp(credentials["last_refresh_at"]),
            "email": credentials["email"],
            "sub": sub,
            "base_url": GROK_OAUTH_BASE_URL,
            "token_endpoint": GROK_OAUTH_TOKEN_URL,
            "redirect_uri": GROK_OAUTH_REDIRECT_URI,
            "disabled": False,
            "headers": {
                "x-grok-client-version": GROK_OAUTH_VERSION,
                "x-xai-token-auth": "xai-grok-cli",
                "x-authenticateresponse": "authenticate-response",
                "x-grok-client-identifier": "grok-pager",
                "User-Agent": GROK_TOKEN_UA,
            },
            "sso": credentials["sso"],
        }

    def _map_grok_result(self, result: dict, *, password: str = "") -> RegistrationResult:
        return RegistrationResult(
            email=result["email"],
            password=password or result.get("password", ""),
            status=AccountStatus.REGISTERED,
            extra={
                "sso": result.get("sso", ""),
                "sso_rw": result.get("sso_rw", ""),
                "given_name": result.get("given_name", ""),
                "family_name": result.get("family_name", ""),
                **{
                    key: result[key]
                    for key in (
                        "registration_mode",
                        "protocol_engine",
                        "protocol_version",
                        "sso_source",
                        "stage_timings_ms",
                    )
                    if key in result
                },
            },
        )

    def _run_protocol_oauth(self, ctx) -> dict:
        from platforms.grok.browser_oauth import register_with_browser_oauth

        return register_with_browser_oauth(
            proxy=ctx.proxy,
            oauth_provider=ctx.identity.oauth_provider,
            email_hint=ctx.identity.email,
            timeout=resolve_timeout(ctx.extra, ("browser_oauth_timeout", "manual_oauth_timeout"), 300),
            log_fn=ctx.log,
            headless=(ctx.executor_type == "headless"),
            chrome_user_data_dir=ctx.identity.chrome_user_data_dir,
            chrome_cdp_url=ctx.identity.chrome_cdp_url,
        )

    def build_browser_registration_adapter(self):
        return BrowserRegistrationAdapter(
            result_mapper=lambda ctx, result: self._map_grok_result(result),
            browser_worker_builder=lambda ctx, artifacts: __import__("platforms.grok.browser_register", fromlist=["GrokBrowserRegister"]).GrokBrowserRegister(
                headless=(ctx.executor_type == "headless"),
                proxy=ctx.proxy,
                otp_callback=artifacts.otp_callback,
                log_fn=ctx.log,
            ),
            browser_register_runner=lambda worker, ctx, artifacts: worker.run(
                email=ctx.identity.email or "",
                password=ctx.password or "",
            ),
            oauth_runner=self._run_protocol_oauth,
            capability=RegistrationCapability(oauth_allowed_executor_types=("headed",)),
            otp_spec=OtpSpec(wait_message="等待验证码...", code_pattern=r"[A-Z0-9]{3}-[A-Z0-9]{3}"),
        )

    def build_protocol_oauth_adapter(self):
        return ProtocolOAuthAdapter(
            oauth_runner=self._run_protocol_oauth,
            result_mapper=lambda ctx, result: self._map_grok_result(result),
        )

    def build_protocol_mailbox_adapter(self):
        return ProtocolMailboxAdapter(
            result_mapper=lambda ctx, result: self._map_grok_result(result),
            worker_builder=lambda ctx, artifacts: __import__("platforms.grok.protocol_mailbox", fromlist=["GrokProtocolMailboxWorker"]).GrokProtocolMailboxWorker(
                captcha_solver=artifacts.captcha_solver,
                proxy=ctx.proxy,
                log_fn=ctx.log,
            ),
            register_runner=lambda worker, ctx, artifacts: worker.run(
                email=ctx.identity.email,
                password=ctx.password,
                otp_callback=artifacts.otp_callback,
            ),
            otp_spec=OtpSpec(wait_message="等待验证码...", code_pattern=r"[A-Z0-9]{3}-[A-Z0-9]{3}"),
            use_captcha=True,
        )

    def check_valid(self, account: Account) -> bool:
        self._last_check_overview = {}

        client_kwargs = {}
        if self.config.proxy:
            client_kwargs["proxy"] = self.config.proxy
        web = GrokWebStatusClient(**client_kwargs).check((account.extra or {}).get("sso"))

        if web.status == "unknown":
            raise TemporaryUpstreamError(web.error_code or "network_error")

        if web.status == "invalid":
            self._last_check_overview = {
                "check_source": "grok_web",
                "check_error_code": web.error_code,
                "check_error": web.error_code,
            }
            return False

        if web.plan == "basic":
            lifecycle_status = "trial"
            plan = "basic"
        elif web.plan in {"super", "heavy"}:
            lifecycle_status = "subscribed"
            plan = web.plan
        else:
            lifecycle_status = "registered"
            plan = "unknown"

        self._last_check_overview = {
            "plan": plan,
            "check_source": "grok_web",
            "check_error_code": web.error_code,
        }
        if plan == "basic":
            self._last_check_overview["subscription_status"] = "trial"
        elif plan in {"super", "heavy"}:
            self._last_check_overview["subscription_status"] = "subscribed"
        return True

    def get_last_check_overview(self) -> dict:
        return dict(getattr(self, "_last_check_overview", {}) or {})

    @classmethod
    def get_platform_actions(cls) -> list:
        return []

    def execute_action(self, action_id: str, account: Account, params: dict) -> dict:
        raise NotImplementedError(f"未知操作: {action_id}")
