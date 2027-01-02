"""平台插件基类"""
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Callable, Optional, Protocol
import random
import string

from platforms.registration import RegistrationEnvProtocol, RegistrationResult, RegistrationUnsupportedError
from core.schemas import Account, RefreshedTokens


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


class VisionProtocol(Protocol):
    provider_key: str
    priority: int
    model: str

    def answer_images(
        self,
        *,
        prompt: str,
        images: list[str],
        timeout: float | None = None,
    ) -> dict[str, Any]: ...


class ProxyPoolProtocol(Protocol):
    def get_next(self) -> Optional[str]: ...

    def report_success(self, url: str) -> None: ...

    def report_fail(self, url: str) -> None: ...


class OAuthWorker(Protocol):
    def run_with_cookies(self, *, sso: str, sso_rw: str) -> dict: ...

    def refresh_with_token(self, refresh_token: str) -> dict: ...


@dataclass
class RegisterConfig:
    """注册任务配置"""
    executor_type: str = "default"   # default | protocol | headless | headed
    captcha_solver: str = "auto"  # auto | <provider_key> | manual
    proxy: Optional[str] = None
    extra: dict = field(default_factory=dict)
    captcha_factory: Callable[[str, dict], CaptchaProtocol] | None = None
    captcha_configured: Callable[[str, dict], bool] | None = None
    captcha_keys: Callable[[], list[str]] = field(default=list)
    phone_callbacks: Callable[..., tuple] | None = None
    vision_providers: Callable[[dict], list[VisionProtocol]] | None = None
    proxy_pool: ProxyPoolProtocol | None = None
    config_getter: Callable[[str, str], str] | None = None
    config_setter: Callable[[str, str], None] | None = None
    config_all: Callable[[], dict[str, str]] | None = None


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
    # Declarative capabilities - override in subclasses
    capabilities: list[str] = []
    # Per-capability label/param overrides - override in subclasses
    capability_overrides: dict[str, dict] = {}

    def __init__(self, config: RegisterConfig = None):
        self.config = config or RegisterConfig()
        self._log_fn = print
        self.config.executor_type = self._resolve_executor_type(self.config.executor_type)

    def set_logger(self, logger):
        self._log_fn = logger or print

    def log(self, message: str):
        self._log_fn(message)

    def _get_config(self, key: str, default: str = "") -> str:
        getter = self.config.config_getter if self.config else None
        if getter is not None:
            return str(getter(key, default) or default)
        return default

    def _get_config_all(self) -> dict[str, str]:
        loader = self.config.config_all if self.config else None
        if loader is not None:
            return dict(loader() or {})
        return {}

    def _resolve_executor_type(self, requested: str) -> str:
        if requested == "default":
            for candidate in ("protocol", "headless", "headed"):
                if candidate in self.supported_executors:
                    self.log(f"[debug] executor_type default → {candidate}")
                    return candidate
            raise NotImplementedError(f"{self.display_name} 未声明任何 supported_executors")
        if requested not in self.supported_executors:
            raise NotImplementedError(
                f"{self.display_name} 暂不支持 '{requested}' 执行器，"
                f"当前支持: {self.supported_executors}"
            )
        return requested

    @classmethod
    def normalize_plan(cls, value: object) -> str:
        candidate = str(value or "").strip()
        return candidate if candidate in cls.allowed_plans else "unknown"

    def _make_random_password(self, length: int = 16, charset: Optional[str] = None) -> str:
        chars = charset or (string.ascii_letters + string.digits + "!@#$")
        return "".join(random.choices(chars, k=length))

    def default_password(self) -> str | None:
        return self._make_random_password()

    def register_protocol(self, env: RegistrationEnvProtocol) -> RegistrationResult:
        raise RegistrationUnsupportedError(f"{self.display_name} 未实现协议邮箱注册适配器")

    def register_browser(self, env: RegistrationEnvProtocol) -> RegistrationResult:
        raise RegistrationUnsupportedError(f"{self.display_name} 未实现浏览器注册适配器")

    def register_oauth(self, env: RegistrationEnvProtocol) -> RegistrationResult:
        raise RegistrationUnsupportedError(f"{self.display_name} 未实现 OAuth 注册")

    @abstractmethod
    def check_valid(self, account: Account) -> bool:
        """检测账号是否有效"""
        ...

    def get_trial_url(self, account: Account) -> Optional[str]:
        """生成试用激活链接（可选实现）"""
        return None

    @classmethod
    def get_platform_actions(cls) -> list:
        """
        Return platform-supported extra operation list, each item format:
        {"id": str, "label": str, "params": [{"key": str, "label": str, "type": str}]}

        Class-level metadata only. Override on platform classes for custom actions.
        Execution stays on execute_action (instance method).
        """
        return cls.get_capability_actions()

    def execute_action(self, action_id: str, account: Account, params: dict) -> dict:
        """
        Execute platform-specific action, return {"ok": bool, "data": any, "error": str}
        """
        if action_id in self.capabilities:
            return self._handle_capability(action_id, account, params)

        raise NotImplementedError(f"Platform {self.name} does not support action: {action_id}")

    def _handle_capability(self, capability_id: str, account: Account, params: dict) -> dict:
        """Handle standard capabilities with default implementations."""
        try:
            if capability_id == "query_state":
                return self._handle_query_state(account, params)
            elif capability_id == "refresh_token":
                return self._handle_refresh_token(account, params)
            elif capability_id == "generate_link":
                return self._handle_generate_link(account, params)
            elif capability_id == "upload_cpa":
                return self._handle_upload_cpa(account, params)
            elif capability_id == "upload_tm":
                return self._handle_upload_tm(account, params)
            elif capability_id == "check_trial":
                return self._handle_check_trial(account, params)
            elif capability_id == "generate_link_browser":
                return self._handle_generate_link_browser(account, params)
            elif capability_id in {"generate_trial_link", "payment_link"}:
                return self._handle_generate_link(account, params)
            elif capability_id == "payment_link_browser":
                return self._handle_generate_link_browser(account, params)
            elif capability_id == "create_api_key":
                return self._handle_create_api_key(account, params)
            else:
                return self._execute_platform_action(capability_id, account, params)
        except NotImplementedError:
            return {"ok": False, "error": f"Capability {capability_id} not implemented for {self.display_name}"}

    def _execute_platform_action(self, action_id: str, account: Account, params: dict) -> dict:
        """Override this method in platform classes for custom actions."""
        raise NotImplementedError(f"Platform {self.name} does not implement action: {action_id}")

    def _handle_query_state(self, account: Account, params: dict) -> dict:
        """Default query_state handler - calls get_quota or returns basic state."""
        quota_data = self.get_quota(account)
        if quota_data:
            return {"ok": True, "data": quota_data}
        return {
            "ok": True,
            "data": {
                "status": account.status.value,
                "user_id": account.user_id,
                "email": account.email,
                "platform": account.platform,
            },
        }

    def _handle_refresh_token(self, account: Account, params: dict) -> dict:
        """Default refresh_token handler - platform should override."""
        raise NotImplementedError(f"Token refresh not implemented for {self.display_name}")

    def _handle_generate_link(self, account: Account, params: dict) -> dict:
        """Default generate_link handler - calls get_trial_url."""
        trial_url = self.get_trial_url(account)
        if trial_url:
            return {"ok": True, "data": {"url": trial_url, "message": "Trial link generated"}}
        raise NotImplementedError(f"Link generation not implemented for {self.display_name}")

    def _handle_upload_cpa(self, account: Account, params: dict) -> dict:
        """Default upload_cpa handler - platform should override."""
        raise NotImplementedError(f"CPA upload not implemented for {self.display_name}")

    def _handle_upload_tm(self, account: Account, params: dict) -> dict:
        """Default upload_tm handler - platform should override."""
        raise NotImplementedError(f"Team Manager upload not implemented for {self.display_name}")

    def _handle_check_trial(self, account: Account, params: dict) -> dict:
        """Default check_trial handler - platform should override."""
        raise NotImplementedError(f"Trial check not implemented for {self.display_name}")

    def _handle_generate_link_browser(self, account: Account, params: dict) -> dict:
        """Default generate_link_browser handler - platform should override."""
        raise NotImplementedError(f"Browser link generation not implemented for {self.display_name}")

    def _handle_create_api_key(self, account: Account, params: dict) -> dict:
        """Default create_api_key handler - platform should override."""
        raise NotImplementedError(f"API key creation not implemented for {self.display_name}")

    @classmethod
    def get_platform_capabilities(cls) -> list:
        return list(cls.capabilities)

    @classmethod
    def get_capability_actions(cls) -> list:
        """Map declared capabilities to action definitions with per-platform overrides."""
        from platforms.capability_registry import CapabilityRegistry

        overrides = getattr(cls, "capability_overrides", {}) or {}
        actions = []
        for cap_id in cls.get_platform_capabilities():
            definition = CapabilityRegistry.get_definition(cap_id)
            if definition:
                override = overrides.get(cap_id, {})
                action = {
                    "id": definition.id,
                    "label": override.get("label", definition.label),
                    "params": override.get("params", definition.param_schema),
                    "sync": override.get("sync", True),
                }
                actions.append(action)
        return actions

    def get_quota(self, account: Account) -> dict:
        """查询账号配额（可选实现）"""
        return {}

    def _make_executor(self):
        """根据 config 创建执行器"""
        return create_executor(self.config.executor_type, proxy=self.config.proxy)

    def _make_captcha(self, **kwargs):
        """根据 config 创建验证码解决器"""
        provider_key = str(kwargs.get("provider_key") or "").strip()
        if not provider_key:
            provider_key = self._resolve_captcha_solver()
        if self.config.captcha_factory is None:
            raise RuntimeError("未注入验证码 provider 工厂")
        solver = self.config.captcha_factory(provider_key, self.config.extra)
        solver.ensure_ready()
        return solver

    def _has_configured_captcha(self, solver_name: str) -> bool:
        configured = self.config.captcha_configured
        return bool(configured and configured(solver_name, self.config.extra))

    def _resolve_captcha_solver(self) -> str:
        candidates = self._get_captcha_solver_candidates()
        if candidates:
            return candidates[0]

        if self.config.executor_type in {"headless", "headed"}:
            raise RuntimeError("浏览器模式未配置默认验证码 provider，请先在设置页启用并设为默认")
        raise RuntimeError("协议模式未配置可用的验证码 provider，请先启用并配置至少一个验证码 provider")

    def _get_captcha_solver_candidates(self) -> list[str]:
        requested = str(self.config.captcha_solver or "").strip().lower()
        if requested and requested not in {"", "auto"}:
            if not self._has_configured_captcha(requested):
                raise RuntimeError(f"{requested} 未配置，无法创建验证码解决器")
            return [requested]

        if self.config.executor_type in {"headless", "headed"}:
            try:
                keys = self.config.captcha_keys()
                browser_key = keys[0] if keys else ""
                if browser_key and self._has_configured_captcha(browser_key):
                    return [browser_key]
            except Exception:
                pass
            return []

        candidates: list[str] = []

        def _append_candidate(key: str) -> None:
            normalized = str(key or "").strip().lower()
            if not normalized or normalized == "manual" or normalized in candidates:
                return
            if self._has_configured_captcha(normalized):
                candidates.append(normalized)

        try:
            for key in self.config.captcha_keys():
                _append_candidate(key)
        except Exception:
            pass

        for solver_name in self.protocol_captcha_order:
            _append_candidate(solver_name)

        return candidates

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
    def create_oauth_worker(
        cls,
        log: Callable[[str], None],
        proxy: str | None,
        *,
        config_getter: Callable[[str, str], str] | None = None,
        config_setter: Callable[[str, str], None] | None = None,
    ) -> OAuthWorker:
        raise NotImplementedError(f"{cls.name} does not support OAuth workers")

    def refresh_lifecycle_tokens(self, account: Account, *, for_cpa: bool = False) -> RefreshedTokens | None:
        """Return refreshed credentials, or None when the account cannot be refreshed."""
        return None

    def refresh_and_sync_cpa(self, account: Account, tokens: RefreshedTokens) -> tuple[str, str]:
        """Validate refreshed credentials and report the CPA sync outcome."""
        return "skipped", ""

    def solve_turnstile_with_fallback(self, page_url: str, site_key: str) -> str:
        errors: list[str] = []
        candidates = self._get_captcha_solver_candidates()
        if not candidates:
            raise RuntimeError("未找到可用的 Turnstile 验证码 provider")

        for provider_key in candidates:
            try:
                self.log(f"尝试 Turnstile provider: {provider_key}")
                solver = self._make_captcha(provider_key=provider_key)
                token = str(solver.solve_turnstile(page_url, site_key) or "").strip()
                if token:
                    return token
                raise RuntimeError("未返回有效 token")
            except Exception as exc:
                errors.append(f"{provider_key}: {exc}")
                self.log(f"Turnstile provider 失败: {provider_key} -> {exc}")

        raise RuntimeError("；".join(errors))
