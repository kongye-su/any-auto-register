from __future__ import annotations

from contextlib import ExitStack
from typing import Any, Callable, Self

from app.providers import provider_factory
from db.config_store import config_store
from platforms.base import CaptchaProtocol, ProxyPoolProtocol, create_executor
from platforms.registration import CaptchaConfigurationError


class PlatformEnv:
    def __init__(
        self,
        *,
        executor_type: str = "protocol",
        captcha_solver: str = "auto",
        proxy: str | None = None,
        extra: dict[str, Any] | None = None,
        log_fn: Callable[[str], None] | None = None,
        protocol_captcha_order: tuple[str, ...] = (),
        proxy_pool: ProxyPoolProtocol | None = None,
        captcha_factory: Callable[[str, dict], CaptchaProtocol] | None = None,
        captcha_configured: Callable[[str, dict], bool] | None = None,
        captcha_keys: Callable[[], list[str]] | None = None,
        executor_factory: Callable[..., Any] | None = None,
        config_getter: Callable[[str, str], str] | None = None,
        config_setter: Callable[[str, str], None] | None = None,
        config_all: Callable[[], dict[str, str]] | None = None,
    ):
        self.executor_type = executor_type
        self.proxy = proxy
        self.extra = extra if extra is not None else {}
        self.log_fn = log_fn or print
        self.proxy_pool = proxy_pool if proxy_pool is not None else provider_factory.proxy_pool
        self._resources = ExitStack()
        self._executor = None
        self._executor_factory = executor_factory or create_executor
        self._captcha_solver = captcha_solver
        self._protocol_captcha_order = protocol_captcha_order
        self._captcha_factory = captcha_factory or provider_factory.create_captcha_solver
        self._captcha_configured = captcha_configured or provider_factory.has_captcha_configured
        self._captcha_keys = captcha_keys or provider_factory.enabled_captcha_keys
        self._config_getter = config_getter or config_store.get
        self._config_setter = config_setter or config_store.set
        self._config_all = config_all or config_store.get_all

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *exc_details):
        try:
            return self._resources.__exit__(*exc_details)
        finally:
            self._executor = None

    def log(self, message: str) -> None:
        self.log_fn(message)

    def _captcha_candidates(self, explicit_key: str = "") -> list[str]:
        requested = explicit_key or str(self._captcha_solver or "").strip().lower()
        if explicit_key or (requested and requested != "auto"):
            if not self._captcha_configured(requested, self.extra):
                raise CaptchaConfigurationError(f"{requested} 未配置，无法创建验证码解决器")
            return [requested]

        if self.executor_type in {"headless", "headed"}:
            try:
                keys = self._captcha_keys()
                key = keys[0] if keys else ""
                if key and self._captcha_configured(key, self.extra):
                    return [key]
            except Exception:
                pass
            return []

        candidates: list[str] = []

        def append_candidate(key: str) -> None:
            key = str(key or "").strip().lower()
            if not key or key == "manual" or key in candidates:
                return
            if self._captcha_configured(key, self.extra):
                candidates.append(key)

        try:
            for key in self._captcha_keys():
                append_candidate(key)
        except Exception:
            pass

        for key in self._protocol_captcha_order:
            append_candidate(key)
        return candidates

    def _create_captcha(self, provider_key: str) -> CaptchaProtocol:
        solver = self._captcha_factory(provider_key.strip(), self.extra)
        solver.ensure_ready()
        return solver

    def get_captcha(self, provider_key: str | None = None) -> CaptchaProtocol:
        candidates = self._captcha_candidates(str(provider_key or "").strip())
        if candidates:
            return self._create_captcha(candidates[0])
        if self.executor_type in {"headless", "headed"}:
            raise CaptchaConfigurationError("浏览器模式未配置默认验证码 provider，请先在设置页启用并设为默认")
        raise CaptchaConfigurationError("协议模式未配置可用的验证码 provider，请先启用并配置至少一个验证码 provider")

    def solve_turnstile(self, page_url: str, site_key: str) -> str:
        candidates = self._captcha_candidates()
        if not candidates:
            raise CaptchaConfigurationError("未找到可用的 Turnstile 验证码 provider")

        errors: list[str] = []
        for key in candidates:
            try:
                self.log(f"尝试 Turnstile provider: {key}")
                solver = self._create_captcha(key)
                token = str(solver.solve_turnstile(page_url, site_key) or "").strip()
                if token:
                    return token
                raise RuntimeError("未返回有效 token")
            except Exception as exc:
                errors.append(f"{key}: {exc}")
                self.log(f"Turnstile provider 失败: {key} -> {exc}")
        raise RuntimeError("；".join(errors))

    def get_executor(self):
        if self._executor is None:
            self._executor = self._resources.enter_context(self._executor_factory(self.executor_type, proxy=self.proxy))
        return self._executor

    def get_config(self, key: str, default: str = "") -> str:
        return str(self._config_getter(key, default) or default)

    def get_config_all(self) -> dict[str, str]:
        return dict(self._config_all() or {})

    def set_config(self, key: str, value: str) -> None:
        self._config_setter(key, value)
