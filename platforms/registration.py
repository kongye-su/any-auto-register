from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable, Protocol

from core.identity import IdentityMaterial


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
    mailbox: Any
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

    def get_captcha(self, provider_key: str | None = None) -> Any: ...

    def solve_turnstile(self, page_url: str, site_key: str) -> str: ...

    def get_executor(self) -> Any: ...

    def get_config(self, key: str, default: str = "") -> str: ...

    def get_config_all(self) -> dict[str, str]: ...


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


class RegistrationError(RuntimeError):
    """注册流程基础异常。"""


class IdentityResolutionError(RegistrationError):
    """身份解析失败。"""


class CaptchaConfigurationError(RegistrationError):
    """验证码配置不可用。"""


class OtpTimeoutError(RegistrationError):
    """验证码等待超时。"""


class BrowserReuseRequiredError(RegistrationError):
    """无头 OAuth 缺少可复用浏览器会话。"""


class RegistrationUnsupportedError(RegistrationError):
    """当前平台或执行器不支持该注册路径。"""
