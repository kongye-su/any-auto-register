from __future__ import annotations

from contextlib import ExitStack
from typing import Any, Callable

from app.providers import provider_factory
from core.identity import IdentityMaterial
from db.config_store import config_store
from platforms.base import BasePlatform, CaptchaProtocol, MailboxProtocol, create_executor
from platforms.registration import CaptchaConfigurationError, RegistrationEnvProtocol


class RegistrationEnv:
    def __init__(
        self,
        platform: BasePlatform,
        *,
        identity: IdentityMaterial,
        password: str | None,
        mailbox: MailboxProtocol | None = None,
        captcha_solver: str = "auto",
        captcha_factory: Callable[[str, dict], CaptchaProtocol] | None = None,
        captcha_configured: Callable[[str, dict], bool] | None = None,
        captcha_keys: Callable[[], list[str]] | None = None,
        phone_callbacks_factory: Callable[[RegistrationEnvProtocol], tuple] | None = None,
        config_getter: Callable[[str, str], str] | None = None,
        config_all: Callable[[], dict[str, str]] | None = None,
    ):
        self._platform = platform
        self._resources = ExitStack()
        self._phone_callbacks_factory = phone_callbacks_factory or provider_factory.build_phone_callbacks
        self._phone_callback = None
        self._executor = None
        self._captcha_solver = captcha_solver
        self._captcha_factory = captcha_factory or provider_factory.create_captcha_solver
        self._captcha_configured = captcha_configured or provider_factory.has_captcha_configured
        self._captcha_keys = captcha_keys or provider_factory.enabled_captcha_keys
        self._config_getter = config_getter or config_store.get
        self._config_all = config_all or config_store.get_all

        self.platform_name = platform.name
        self.platform_display_name = platform.display_name
        self.executor_type = platform.config.executor_type
        self.proxy = platform.config.proxy
        self.headless = self.executor_type == "headless"
        self.extra = platform.config.extra
        self.email = identity.email
        self.password: str | None = password
        self.identity = identity
        self.mailbox = mailbox
        self.oauth_provider = identity.oauth_provider
        self.chrome_user_data_dir = identity.chrome_user_data_dir
        self.chrome_cdp_url = identity.chrome_cdp_url
        self.log_fn = platform.log

    def __enter__(self) -> RegistrationEnv:
        return self

    def __exit__(self, *exc_details):
        return self._resources.__exit__(*exc_details)

    def log(self, message: str) -> None:
        self.log_fn(message)

    def timeout(self, *keys: str, default: int) -> int:
        for key in keys:
            value = self.extra.get(key)
            if value not in (None, ""):
                return int(value)
        return int(default)

    def otp_callback(
        self, *, keyword: str = "", timeout: int | None = None, code_pattern: str | None = None,
        wait_message: str = "等待验证码...", success_label: str = "验证码",
    ) -> Callable[[], str | None] | None:
        mailbox, account = self.mailbox, self.identity.mailbox_account
        if not mailbox or not account:
            return None

        def wait() -> str | None:
            self.log(wait_message)
            options = {"keyword": keyword, "before_ids": self.identity.before_ids}
            if timeout is not None:
                options["timeout"] = timeout
            if code_pattern:
                options["code_pattern"] = code_pattern
            code = mailbox.wait_for_code(account, **options)
            if code:
                self.log(f"{success_label}: {code}")
            return code

        return wait

    def wait_otp(self, **kwargs: Any) -> str | None:
        callback = self.otp_callback(**kwargs)
        return callback() if callback else None

    def link_callback(
        self, *, keyword: str = "", timeout: int | None = None, wait_message: str = "等待验证链接邮件...",
        success_label: str = "验证链接", preview_chars: int = 80,
    ) -> Callable[[], str | None] | None:
        mailbox, account = self.mailbox, self.identity.mailbox_account
        if not mailbox or not account:
            return None

        def wait() -> str | None:
            self.log(wait_message)
            options = {"keyword": keyword, "before_ids": mailbox.get_current_ids(account)}
            if timeout is not None:
                options["timeout"] = timeout
            link = mailbox.wait_for_link(account, **options)
            if link:
                preview = link if len(link) <= preview_chars else f"{link[:preview_chars]}..."
                self.log(f"{success_label}: {preview}")
            return link

        return wait

    def wait_link(self, **kwargs: Any) -> str | None:
        callback = self.link_callback(**kwargs)
        return callback() if callback else None

    def phone_callback(self) -> Callable[..., str] | None:
        if self._phone_callbacks_factory is not None:
            callback, cleanup = self._phone_callbacks_factory(self)
            if cleanup:
                self._resources.callback(cleanup)
            self._phone_callback = callback
            self._phone_callbacks_factory = None
        return self._phone_callback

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

        for key in self._platform.protocol_captcha_order:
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
            self._executor = self._resources.enter_context(create_executor(self.executor_type, proxy=self.proxy))
        return self._executor

    def get_config(self, key: str, default: str = "") -> str:
        return str(self._config_getter(key, default) or default)

    def get_config_all(self) -> dict[str, str]:
        return dict(self._config_all() or {})
