from __future__ import annotations

from typing import Any, Callable

from app.platforms.platform_runtime import PlatformRuntime
from app.platforms.registration_env import RegistrationEnv
from core.identity import IdentityMaterial, create_identity_provider, normalize_identity_provider
from core.mailbox_context import mailbox_context
from core.schemas import Account, AccountStatus
from platforms import get
from platforms.base import MailboxProtocol
from platforms.registration import (
    BrowserReuseRequiredError,
    IdentityResolutionError,
    RegistrationResult,
    RegistrationUnsupportedError,
)


class RegistrationRunner:
    def run(
        self,
        platform_name: str,
        *,
        executor_type: str = "default",
        captcha_solver: str = "auto",
        proxy: str | None = None,
        extra: dict[str, Any] | None = None,
        email: str | None = None,
        password: str | None = None,
        mailbox: MailboxProtocol | None = None,
        log_fn: Callable[[str], None] | None = None,
    ) -> Account:
        platform_class = get(platform_name)
        config = PlatformRuntime.registration_config(
            executor_type=executor_type, captcha_solver=captcha_solver, proxy=proxy, extra=dict(extra or {}),
        )
        platform = platform_class(config=config)
        platform.set_logger(log_fn)
        password = password or platform.default_password()

        mode = normalize_identity_provider(config.extra.get("identity_provider"))
        if mode not in platform.supported_identity_modes:
            raise NotImplementedError(
                f"{platform.display_name} 暂不支持 identity_provider='{mode}'，"
                f"当前支持: {platform.supported_identity_modes}"
            )
        identity = create_identity_provider(mode, mailbox=mailbox, extra=config.extra).resolve(email)
        is_oauth = identity.identity_provider == "oauth_browser"
        if not is_oauth and not identity.email:
            raise ValueError(
                f"{platform.display_name} 注册流程未获取到可用邮箱，"
                "请提供 email 或配置支持的 identity_provider"
            )

        executor = config.executor_type
        uses_browser = executor in ("headless", "headed")
        if uses_browser:
            platform.log(f"使用浏览器模式注册: {identity.email or '(oauth)'}")

        with RegistrationEnv(
            platform, identity=identity, password=password, mailbox=mailbox, captcha_solver=captcha_solver,
        ) as env:
            if is_oauth:
                if platform.oauth_executors and executor not in platform.oauth_executors:
                    allowed = ", ".join(platform.oauth_executors)
                    raise RegistrationUnsupportedError(f"{platform.display_name} 当前 OAuth 仅支持 executor_type={allowed}")
                if env.headless and platform.oauth_headless_requires_reuse and not (
                    (env.chrome_user_data_dir or "").strip() or (env.chrome_cdp_url or "").strip()
                ):
                    raise BrowserReuseRequiredError(
                        f"{platform.display_name} 无头 OAuth 需要配置 chrome_user_data_dir 或 chrome_cdp_url，"
                        "以便复用本机已登录的浏览器会话"
                    )
                result = platform.register_oauth(env)
            elif uses_browser:
                if not identity.has_mailbox:
                    raise IdentityResolutionError(f"{platform.display_name} 浏览器邮箱注册依赖 mailbox provider")
                result = platform.register_browser(env)
            else:
                platform.log(f"邮箱: {identity.email}")
                if not identity.has_mailbox:
                    raise IdentityResolutionError(
                        f"{platform.display_name} 注册流程依赖 mailbox provider，当前未获取到邮箱账号"
                    )
                result = platform.register_protocol(env)

        return _account_from_result(platform.name, result, identity, mail_provider=config.extra.get("mail_provider", ""))


def _account_from_result(
    platform_name: str, result: RegistrationResult, identity: IdentityMaterial, *, mail_provider: str,
) -> Account:
    status = result.status or AccountStatus.REGISTERED
    if isinstance(status, str):
        try:
            status = AccountStatus(status)
        except ValueError:
            status = AccountStatus.REGISTERED

    snapshot = {
        "identity_provider": identity.identity_provider or "",
        "resolved_email": identity.email or "",
        "oauth_provider": identity.oauth_provider or "",
        "chrome_user_data_dir": identity.chrome_user_data_dir or "",
        "chrome_cdp_url": identity.chrome_cdp_url or "",
        "metadata": dict(identity.metadata or {}),
    }
    extra = dict(result.extra or {})
    extra["identity"] = snapshot
    provider_resources = list(extra.get("provider_resources") or [])
    if mailbox_account := identity.mailbox_account:
        credentials = mailbox_context(getattr(mailbox_account, "extra", None))
        provider_key = credentials.get("mailbox_provider_key") or mail_provider
        mailbox_snapshot = {
            "provider": provider_key,
            "email": getattr(mailbox_account, "email", "") or "",
            "external_id": str(getattr(mailbox_account, "external_id", "") or ""),
            "extra": credentials,
        }
        snapshot["mailbox"] = extra["verification_mailbox"] = mailbox_snapshot
        if provider_key:
            provider_resources.append({
                "provider_type": "mailbox",
                "provider_key": provider_key,
                "resource_id": mailbox_snapshot["external_id"],
                "resource_value": mailbox_snapshot["email"],
                "credentials": mailbox_context(credentials),
            })
    if provider_resources:
        extra["provider_resources"] = provider_resources

    return Account(
        platform=platform_name,
        email=result.email,
        password=result.password,
        user_id=result.user_id,
        region=result.region,
        token=result.token,
        status=status,
        trial_end_time=result.trial_end_time,
        extra=extra,
    )
