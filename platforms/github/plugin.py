"""GitHub platform plugin."""
from __future__ import annotations

import json
import secrets
import string

from core.base_mailbox import BaseMailbox
from core.base_platform import Account, AccountStatus, BasePlatform, RegisterConfig
from core.registration import BrowserRegistrationAdapter, OtpSpec, RegistrationResult
from core.registry import register
from platforms.github.account_status import GithubAccountStatusClient, extract_session_cookie
from platforms.github.errors import TemporaryUpstreamError


def generate_github_password(length: int = 16) -> str:
    """Generate a password that satisfies GitHub strength requirements."""
    size = max(int(length or 16), 12)
    specials = "!@#$%^&*"
    required = [
        secrets.choice(string.ascii_lowercase),
        secrets.choice(string.ascii_uppercase),
        secrets.choice(string.digits),
        secrets.choice(specials),
    ]
    pool = string.ascii_letters + string.digits + specials
    required.extend(secrets.choice(pool) for _ in range(size - len(required)))
    secrets.SystemRandom().shuffle(required)
    return "".join(required)


def generate_github_username() -> str:
    adjectives = (
        "swift", "quiet", "bright", "calm", "bold", "clear", "lucky", "noble",
        "rapid", "steady", "vivid", "wise",
    )
    nouns = (
        "otter", "falcon", "orchid", "cedar", "comet", "river", "maple", "pixel",
        "nova", "harbor", "ember", "quartz",
    )
    suffix = secrets.randbelow(9000) + 1000
    return f"{secrets.choice(adjectives)}{secrets.choice(nouns)}{suffix}"


@register
class GithubPlatform(BasePlatform):
    name = "github"
    display_name = "GitHub"
    version = "1.0.0"
    allowed_plans = ("unknown",)
    supported_identity_modes = ["mailbox"]
    supported_executors = ["headed", "headless"]

    def __init__(self, config: RegisterConfig = None, mailbox: BaseMailbox = None):
        # Status checks construct platforms with the default protocol executor.
        # GitHub only registers via headed browser, so normalize check-only configs.
        super().__init__(config)
        self.mailbox = mailbox
        self._last_check_overview: dict = {}

    def _prepare_registration_password(self, password: str | None) -> str | None:
        if password:
            return password
        return generate_github_password()

    def _map_github_result(self, result: dict, *, password: str = "") -> RegistrationResult:
        cookies = result.get("cookies")
        if isinstance(cookies, (list, dict)):
            cookies_json = json.dumps(cookies, ensure_ascii=False)
        else:
            cookies_json = str(cookies or "")

        cookie_names = result.get("cookie_names") or []
        if not isinstance(cookie_names, list):
            cookie_names = []

        session_cookie = str(result.get("session_cookie") or extract_session_cookie(cookies) or "")
        username = str(result.get("username") or "")
        extra = {
            "username": username,
            "session_cookie": session_cookie,
            "cookies": cookies_json,
            "cookie_names": [str(name) for name in cookie_names],
            "browser_backend": str(result.get("browser_backend") or "camoufox"),
            "arkose_stats": dict(result.get("arkose_stats") or {}),
            "account_overview": dict(result.get("account_overview") or {}),
        }
        return RegistrationResult(
            email=str(result.get("email") or ""),
            password=password or str(result.get("password") or ""),
            user_id=username,
            token="",
            status=AccountStatus.REGISTERED,
            extra=extra,
        )

    def _browser_preflight(self, ctx) -> None:
        executor = str(ctx.executor_type or "").strip().lower()
        if executor not in {"headed", "headless"}:
            raise RuntimeError("GitHub registration only supports headed/headless browser")
        if executor == "headless":
            from core.base_vision import list_enabled_vision_providers

            providers = list_enabled_vision_providers(ctx.extra or {})
            if not providers:
                raise RuntimeError(
                    "GitHub headless registration requires at least one configured Vision provider"
                )
            ctx.log(f"GitHub vision providers ready: {len(providers)}")
        mail_provider = str((ctx.extra or {}).get("mail_provider") or "").strip().lower()
        if mail_provider and mail_provider not in {"outlook_email_api", "local_ms_pool"}:
            ctx.log(
                f"GitHub risk tip: mail provider '{mail_provider}' may be rejected; "
                "prefer outlook_email_api or local_ms_pool"
            )

    def build_browser_registration_adapter(self):
        return BrowserRegistrationAdapter(
            result_mapper=lambda ctx, result: self._map_github_result(result, password=ctx.password or ""),
            browser_worker_builder=lambda ctx, artifacts: __import__(
                "platforms.github.browser_register",
                fromlist=["GithubBrowserRegister"],
            ).GithubBrowserRegister(
                headless=(ctx.executor_type == "headless"),
                proxy=ctx.proxy,
                otp_callback=artifacts.otp_callback,
                log_fn=ctx.log,
                executor_type=ctx.executor_type,
                keep_open_on_failure=bool((ctx.extra or {}).get("keep_browser_on_failure")),
                manual_arkose_timeout=int((ctx.extra or {}).get("github_manual_arkose_timeout", 300) or 300),
                prefer_vision=bool((ctx.extra or {}).get("github_prefer_vision", True)),
                max_session_attempts=int((ctx.extra or {}).get("github_max_sessions", 8) or 8),
            ),
            browser_register_runner=lambda worker, ctx, artifacts: worker.run(
                email=ctx.identity.email or "",
                password=ctx.password or "",
            ),
            otp_spec=OtpSpec(
                keyword="GitHub",
                timeout=180,
                code_pattern=r"\b(\d{6,8})\b",
                wait_message="Waiting for GitHub launch code...",
                success_label="GitHub launch code",
            ),
            preflight=self._browser_preflight,
        )

    def check_valid(self, account: Account) -> bool:
        self._last_check_overview = {}
        extra = dict(account.extra or {})
        cookies = extra.get("cookies")
        if not cookies and extra.get("session_cookie"):
            cookies = {
                "user_session": str(extra.get("session_cookie") or ""),
            }

        client_kwargs = {}
        if self.config and self.config.proxy:
            client_kwargs["proxy"] = self.config.proxy
        web = GithubAccountStatusClient(**client_kwargs).check(cookies)

        if web.status == "unknown":
            raise TemporaryUpstreamError(web.error_code or "network_error")

        if web.status == "invalid":
            self._last_check_overview = {
                "check_source": "github_settings",
                "check_error_code": web.error_code,
                "plan": "unknown",
            }
            return False

        self._last_check_overview = {
            "plan": "unknown",
            "lifecycle_status": "registered",
            "check_source": "github_settings",
            "username": web.username or extra.get("username") or account.user_id or "",
            "remote_email": web.remote_email or account.email or "",
            "check_error_code": web.error_code,
        }
        return True

    def get_last_check_overview(self) -> dict:
        return dict(getattr(self, "_last_check_overview", {}) or {})

    def get_platform_actions(self) -> list:
        return []

    def execute_action(self, action_id: str, account: Account, params: dict) -> dict:
        raise NotImplementedError(f"Unknown action: {action_id}")
