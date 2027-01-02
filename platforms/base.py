"""平台插件基类"""
from abc import ABC, abstractmethod
from typing import Any, Callable, Optional, Protocol
import random
import string

from core.schemas import Account, RefreshedTokens
from platforms.operations import ActionResult, ActionSpec, CheckResult, PlatformEnvProtocol
from platforms.registration import RegistrationEnvProtocol, RegistrationResult, RegistrationUnsupportedError


def create_executor(executor_type: str, *, proxy: str | None = None):
    if executor_type == "protocol":
        from .executors.protocol import ProtocolExecutor

        return ProtocolExecutor(proxy=proxy)
    if executor_type in {"headless", "headed"}:
        from .executors.playwright import PlaywrightExecutor

        return PlaywrightExecutor(proxy=proxy, headless=executor_type == "headless")
    raise ValueError(f"未知执行器类型: {executor_type}")


class MailboxProtocol(Protocol):
    def acquire_mailbox(self) -> Any: ...

    def wait_for_code(
        self,
        account: Any,
        keyword: str = "",
        timeout: int = 120,
        before_ids: set | None = None,
        code_pattern: str | None = None,
    ) -> str | None: ...

    def get_current_ids(self, account: Any) -> set: ...

    def wait_for_link(
        self,
        account: Any,
        keyword: str = "",
        timeout: int = 120,
        before_ids: set | None = None,
    ) -> str | None: ...


class CaptchaProtocol(Protocol):
    def ensure_ready(self) -> None: ...

    def solve_turnstile(self, page_url: str, site_key: str) -> str: ...

    def solve_image(self, image_b64: str) -> str: ...


class ProxyPoolProtocol(Protocol):
    def get_next(self) -> Optional[str]: ...

    def report_success(self, url: str) -> None: ...

    def report_fail(self, url: str) -> None: ...


class OAuthWorker(Protocol):
    def run_with_cookies(self, *, sso: str, sso_rw: str) -> dict: ...

    def refresh_with_token(self, refresh_token: str) -> dict: ...


class BasePlatform(ABC):
    # 子类必须定义
    name: str = ""
    display_name: str = ""
    version: str = "1.0.0"
    # 平台能力由数据库表提供；类上不再保留业务配置默认值。
    supported_executors: list = []
    supported_identity_modes: list = []
    supported_oauth_providers: list = []
    allowed_plans: tuple[str, ...] = ("unknown",)
    protocol_captcha_order: tuple[str, ...] = ()
    oauth_executors: tuple[str, ...] = ()
    oauth_headless_requires_reuse: bool = False
    actions: tuple[ActionSpec, ...] = ()
    unsupported_action_error: str = "Platform {name} does not support action: {action_id}"

    @classmethod
    def resolve_executor_type(cls, requested: str, log_fn: Callable[[str], None] | None = None) -> str:
        if requested == "default":
            for candidate in ("protocol", "headless", "headed"):
                if candidate in cls.supported_executors:
                    if log_fn is not None:
                        log_fn(f"[debug] executor_type default → {candidate}")
                    return candidate
            raise NotImplementedError(f"{cls.display_name} 未声明任何 supported_executors")
        if requested not in cls.supported_executors:
            raise NotImplementedError(
                f"{cls.display_name} 暂不支持 '{requested}' 执行器，"
                f"当前支持: {cls.supported_executors}"
            )
        return requested

    @classmethod
    def normalize_plan(cls, value: object) -> str:
        candidate = str(value or "").strip()
        return candidate if candidate in cls.allowed_plans else "unknown"

    def default_password(self) -> str | None:
        return "".join(random.choices(string.ascii_letters + string.digits + "!@#$", k=16))

    def register_protocol(self, env: RegistrationEnvProtocol) -> RegistrationResult:
        raise RegistrationUnsupportedError(f"{self.display_name} 未实现协议邮箱注册适配器")

    def register_browser(self, env: RegistrationEnvProtocol) -> RegistrationResult:
        raise RegistrationUnsupportedError(f"{self.display_name} 未实现浏览器注册适配器")

    def register_oauth(self, env: RegistrationEnvProtocol) -> RegistrationResult:
        raise RegistrationUnsupportedError(f"{self.display_name} 未实现 OAuth 注册")

    @abstractmethod
    def check_valid(self, account: Account, env: PlatformEnvProtocol) -> CheckResult:
        """检测账号是否有效"""
        ...

    @classmethod
    def get_platform_actions(cls) -> list[dict]:
        return [
            {"id": spec.id, "label": spec.label, "params": spec.params, "sync": spec.sync}
            for spec in cls.actions
        ]

    @classmethod
    def get_platform_capabilities(cls) -> list[str]:
        return [spec.id for spec in cls.actions]

    def execute_action(self, action_id: str, account: Account, params: dict, env: PlatformEnvProtocol) -> ActionResult:
        for spec in self.actions:
            if action_id == spec.id or action_id in spec.aliases:
                return spec.handler(self, account, params, env)
        raise NotImplementedError(self.unsupported_action_error.format(name=self.name, action_id=action_id))

    @classmethod
    def on_registered(
        cls,
        account: Account,
        log: Callable[[str], None],
        *,
        config: dict[str, str] | None = None,
    ) -> None:
        """Run platform-specific follow-up after the account is saved."""

    @classmethod
    def export_cpa(cls, credentials: dict) -> dict:
        raise NotImplementedError(f"{cls.name} does not support CPA export")

    @classmethod
    def create_oauth_worker(cls, env: PlatformEnvProtocol) -> OAuthWorker:
        raise NotImplementedError(f"{cls.name} does not support OAuth workers")

    def refresh_lifecycle_tokens(
        self, account: Account, env: PlatformEnvProtocol, *, for_cpa: bool = False,
    ) -> RefreshedTokens | None:
        """Return refreshed credentials, or None when the account cannot be refreshed."""
        return None

    def refresh_and_sync_cpa(
        self, account: Account, tokens: RefreshedTokens, env: PlatformEnvProtocol,
    ) -> tuple[str, str]:
        """Validate refreshed credentials and report the CPA sync outcome."""
        return "skipped", ""
