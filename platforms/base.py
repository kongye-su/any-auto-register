"""平台插件基类"""
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from inspect import signature
from typing import Any, Callable, Optional, Protocol
import random
import string

from core.schemas import Account, RefreshedTokens
from platforms.operations import ActionResult, ActionSpec, CheckResult, PlatformEnvProtocol, build_account_overview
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


@dataclass
class RegisterConfig:
    """shortcut: GitHub and Grok still import this type, remove after Wave 7."""
    executor_type: str = "default"   # default | protocol | headless | headed
    captcha_solver: str = "auto"  # auto | <provider_key> | manual
    proxy: Optional[str] = None
    extra: dict = field(default_factory=dict)
    captcha_factory: Callable[[str, dict], CaptchaProtocol] | None = None
    captcha_configured: Callable[[str, dict], bool] | None = None
    captcha_keys: Callable[[], list[str]] = field(default=list)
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
    actions: tuple[ActionSpec, ...] = ()

    # shortcut: install the old API only on unported plugins, remove after Wave 7.
    def __init_subclass__(cls, **kwargs):
        super().__init_subclass__(**kwargs)
        if "check_valid" in cls.__dict__ and len(signature(cls.check_valid).parameters) == 2:
            for name, method in vars(_LegacyPlugin).items():
                if not name.startswith("__") and name not in cls.__dict__:
                    setattr(cls, name, method)

    def __init__(self, config: RegisterConfig | None = None):
        if getattr(type(self), "log", None) is _LegacyPlugin.log:
            _LegacyPlugin.__init__(self, config)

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

    def execute_action(self, action_id: str, account: Account, params: dict, env: PlatformEnvProtocol) -> ActionResult:
        for spec in self.actions:
            if action_id == spec.id or action_id in spec.aliases:
                return spec.handler(self, account, params, env)
        raise NotImplementedError(f"Platform {self.name} does not support action: {action_id}")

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


class _LegacyPlugin:
    """Instance helpers for plugins that still implement the pre-Wave 7 API."""

    def __init__(self, config: RegisterConfig | None):
        self.config = config or RegisterConfig()
        self._log_fn = print
        self.config.executor_type = self.resolve_executor_type(self.config.executor_type)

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

    @classmethod
    def get_platform_capabilities(cls) -> list:
        return list(getattr(cls, "capabilities", ()))

    @classmethod
    def get_platform_actions(cls) -> list[dict]:
        """Map declared capabilities to action definitions with per-platform overrides."""
        from platforms.capability_registry import STANDARD_CAPABILITIES

        overrides = getattr(cls, "capability_overrides", {}) or {}
        actions = []
        for cap_id in cls.get_platform_capabilities():
            definition = STANDARD_CAPABILITIES.get(cap_id)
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

    def execute_action(self, action_id: str, account: Account, params: dict) -> dict:
        if action_id not in self.get_platform_capabilities():
            raise NotImplementedError(f"Platform {self.name} does not support action: {action_id}")
        handler_name = {
            "generate_trial_link": "generate_link",
            "payment_link": "generate_link",
            "payment_link_browser": "generate_link_browser",
        }.get(action_id, action_id)
        try:
            handler = getattr(self, f"_handle_{handler_name}", None)
            if handler is not None:
                return handler(account, params)
            if action_id not in {"upload_cpa", "upload_tm"}:
                custom = getattr(self, "_execute_platform_action", None)
                if custom is not None:
                    return custom(action_id, account, params)
        except NotImplementedError:
            pass
        return {"ok": False, "error": f"Capability {action_id} not implemented for {self.display_name}"}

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

    def solve_turnstile_with_fallback(self, page_url: str, site_key: str) -> str:
        if env := getattr(self, "_operation_env", None):
            return env.solve_turnstile(page_url, site_key)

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


_LEGACY_CREDENTIAL_FIELDS = {
    "access_token",
    "refresh_token",
    "session_token",
    "id_token",
    "api_key",
    "client_id",
    "client_secret",
    "workspace_id",
    "accessToken",
    "refreshToken",
    "sessionToken",
    "idToken",
    "clientId",
    "clientSecret",
    "workspaceId",
    "account_id",
    "accountId",
    "org_id",
    "orgId",
    "auth_token",
    "authToken",
}


def _legacy_overview(platform: str, data: dict[str, Any]) -> dict[str, Any] | None:
    overview = build_account_overview(platform, data)
    if overview is None or platform not in {"cursor", "kiro"}:
        return overview
    usage_summary = data.get("usage_summary") or {}
    if platform == "cursor" and isinstance(usage_summary.get("models"), dict):
        usage_models = []
        for model_name, info in usage_summary["models"].items():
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

    if platform == "kiro" and isinstance(usage_summary, dict):
        if usage_summary.get("next_reset_at"):
            overview["next_reset_at"] = usage_summary.get("next_reset_at")
        if usage_summary.get("days_until_reset") is not None:
            overview["days_until_reset"] = usage_summary.get("days_until_reset")
            overview["chips"].append(f"重置 {usage_summary.get('days_until_reset')} 天")
        breakdowns = []
        for item in usage_summary.get("breakdowns") or []:
            if not isinstance(item, dict):
                continue
            breakdowns.append({
                "display_name": item.get("display_name"),
                "current_usage": item.get("current_usage"),
                "usage_limit": item.get("usage_limit"),
                "remaining_usage": item.get("remaining_usage"),
                "trial_status": item.get("trial_status"),
                "trial_expiry": item.get("trial_expiry"),
                "trial_remaining_usage": item.get("trial_remaining_usage"),
            })
            label = item.get("display_name") or item.get("resource_type") or "usage"
            chip = f"{label} {item.get('current_usage', 0)}/{item.get('usage_limit', '-')}"
            if item.get("trial_status"):
                chip += f" · {item['trial_status']}"
            overview["chips"].append(chip)
        if breakdowns:
            overview["usage_breakdowns"] = breakdowns

    return overview


class _LegacyOperations:
    """shortcut: translate legacy plugin outputs at the platform boundary, remove after Wave 7."""

    def __init__(self, platform_class):
        self.platform_class = platform_class

    def _instance(self, env: PlatformEnvProtocol):
        if not issubclass(self.platform_class, BasePlatform):
            return self.platform_class()
        executor = env.executor_type if env.executor_type in self.platform_class.supported_executors else "default"
        plugin = self.platform_class(RegisterConfig(
            executor_type=executor, proxy=env.proxy, extra=env.extra, proxy_pool=env.proxy_pool,
            config_getter=env.get_config, config_setter=env.set_config, config_all=env.get_config_all,
        ))
        plugin._operation_env = env
        plugin._log_fn = env.log_fn
        return plugin

    def check_valid(self, account: Account, env: PlatformEnvProtocol) -> CheckResult:
        plugin = self._instance(env)
        valid = plugin.check_valid(account)
        overview = getattr(plugin, "get_last_check_overview", None)
        return CheckResult(valid, (overview() or {}) if overview else {})

    def execute_action(self, action_id: str, account: Account, params: dict, env: PlatformEnvProtocol) -> ActionResult:
        raw = self._instance(env).execute_action(action_id, account, params)
        result = ActionResult(ok=bool(raw.get("ok")), data=raw.get("data"), error=str(raw.get("error", "")))
        if result.ok and isinstance(result.data, dict):
            oauth_fields = {"access_token", "refresh_token", "id_token", "client_id", "client_secret"}
            for key, value in result.data.items():
                if key in _LEGACY_CREDENTIAL_FIELDS and value not in (None, ""):
                    target = result.oauth_tokens if key in oauth_fields else result.credentials
                    target[key] = value
            plan = result.data.get("plan")
            if action_id in {"get_account_state", "query_state"}:
                result.overview = _legacy_overview(account.platform, result.data)
            if plan not in (None, ""):
                if plan:
                    result.plan = str(plan)
                elif not result.overview:
                    result.overview = {"plan": ""}
        return result

    def refresh_lifecycle_tokens(self, account: Account, env: PlatformEnvProtocol, *, for_cpa: bool = False):
        plugin = self._instance(env)
        if "env" in signature(plugin.refresh_lifecycle_tokens).parameters:
            return plugin.refresh_lifecycle_tokens(account, env, for_cpa=for_cpa)
        return plugin.refresh_lifecycle_tokens(account, for_cpa=for_cpa)

    def refresh_and_sync_cpa(self, account: Account, tokens: RefreshedTokens, env: PlatformEnvProtocol):
        plugin = self._instance(env)
        if "env" in signature(plugin.refresh_and_sync_cpa).parameters:
            return plugin.refresh_and_sync_cpa(account, tokens, env)
        return plugin.refresh_and_sync_cpa(account, tokens)

    def create_oauth_worker(self, env: PlatformEnvProtocol) -> OAuthWorker:
        create_worker = self.platform_class.create_oauth_worker
        if "env" in signature(create_worker).parameters:
            return create_worker(env)
        return create_worker(env.log_fn, env.proxy, config_getter=env.get_config, config_setter=env.set_config)


def operation_platform(platform_class):
    check_valid = getattr(platform_class, "check_valid", None)
    if check_valid is not None and len(signature(check_valid).parameters) == 2:
        return _LegacyOperations(platform_class)
    return platform_class()
