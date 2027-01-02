from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Callable, Protocol

from core.identity import IdentityMaterial

if TYPE_CHECKING:
    from platforms.base import CaptchaProtocol, MailboxProtocol
    from platforms.executors.base import BaseExecutor


class RegistrationEnvProtocol(Protocol):
    platform_name: str
    platform_display_name: str
    executor_type: str
    proxy: str | None
    headless: bool
    extra: dict[str, Any]
    email: str
    password: str | None
    identity: IdentityMaterial
    mailbox: MailboxProtocol | None
    oauth_provider: str
    chrome_user_data_dir: str
    chrome_cdp_url: str
    log_fn: Callable[[str], None]

    def log(self, message: str) -> None: ...

    def timeout(self, *keys: str, default: int) -> int: ...

    def otp_callback(
        self, *, keyword: str = "", timeout: int | None = None, code_pattern: str | None = None,
        wait_message: str = "等待验证码...", success_label: str = "验证码",
    ) -> Callable[[], str | None] | None: ...

    def wait_otp(self, **kwargs: Any) -> str | None: ...

    def link_callback(
        self, *, keyword: str = "", timeout: int | None = None, wait_message: str = "等待验证链接邮件...",
        success_label: str = "验证链接", preview_chars: int = 80,
    ) -> Callable[[], str | None] | None: ...

    def wait_link(self, **kwargs: Any) -> str | None: ...

    def phone_callback(self) -> Callable[..., str] | None: ...

    def get_captcha(self, provider_key: str | None = None) -> CaptchaProtocol: ...

    def solve_turnstile(self, page_url: str, site_key: str) -> str: ...

    def get_executor(self) -> BaseExecutor: ...

    def get_config(self, key: str, default: str = "") -> str: ...

    def get_config_all(self) -> dict[str, str]: ...


@dataclass(slots=True)
class RegistrationCapability:
    oauth_allowed_executor_types: tuple[str, ...] | None = None
    oauth_headless_requires_browser_reuse: bool = False
    browser_mailbox_requires_email: bool = True
    browser_mailbox_requires_mailbox: bool = True
    protocol_mailbox_requires_email: bool = True
    protocol_mailbox_requires_mailbox: bool = True


@dataclass(slots=True)
class RegistrationContext:
    platform_name: str
    platform_display_name: str
    platform: Any
    identity: Any
    config: Any
    email: str | None
    password: str | None
    log_fn: Callable[[str], None]

    @property
    def executor_type(self) -> str:
        return str(getattr(self.config, "executor_type", "") or "protocol")

    @property
    def proxy(self) -> str | None:
        return getattr(self.config, "proxy", None)

    @property
    def extra(self) -> dict[str, Any]:
        return dict(getattr(self.config, "extra", {}) or {})

    def log(self, message: str) -> None:
        self.log_fn(message)


@dataclass(slots=True)
class RegistrationArtifacts:
    otp_callback: Callable[[], str] | None = None
    verification_link_callback: Callable[[], str] | None = None
    phone_callback: Callable[[], str] | None = None
    phone_cleanup: Callable[[], None] | None = None
    captcha_solver: Any = None
    executor: Any = None
    raw_result: Any = None
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class RegistrationResult:
    email: str
    password: str
    user_id: str = ""
    region: str = ""
    token: str = ""
    status: Any = None
    trial_end_time: int = 0
    extra: dict[str, Any] = field(default_factory=dict)
