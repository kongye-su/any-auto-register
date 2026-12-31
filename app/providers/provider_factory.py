"""Resolve saved provider settings and build providers through their driver registry."""
from __future__ import annotations

import logging
from typing import Any, Protocol

from providers import create_provider
from providers.captcha import solver_manager
from providers.captcha.base import BaseCaptcha
from providers.mailbox.base import BaseMailbox, FallbackMailbox, MailboxAccount
from providers.sms.base import BaseSmsProvider, PhoneCallbackController
from providers.vision.base import BaseVision
from db.config_store import config_store
from db.database import ProviderDefinitionModel
from app.providers.proxy_pool import ProxyPool
from providers.proxy.base import BaseProxyProvider
from db.provider_definitions_repository import ProviderDefinitionsRepository
from db.provider_settings_repository import ProviderSettingsRepository

logger = logging.getLogger(__name__)


SOLVER_AUTOSTART_KEY = "local_solver_autostart"


def startup_all(autostart_solver: bool | None = None) -> None:
    if autostart_solver is None:
        autostart_solver = config_store.get(SOLVER_AUTOSTART_KEY) == "true"
    solver_manager.startup(bool(autostart_solver))


def shutdown_all() -> None:
    solver_manager.shutdown()


def is_solver_running() -> bool:
    return solver_manager.is_running()


def get_solver_status() -> dict:
    return solver_manager.get_status()


def restart_solver_async() -> None:
    solver_manager.restart_async()


def create_configured_provider(definition: ProviderDefinitionModel, values: dict):
    """Construct a provider from supplied values and definition defaults."""
    config = ProviderSettingsRepository.with_field_defaults(definition, values)
    if definition.driver_type == "generic_http_mailbox" and definition.provider_type == "mailbox":
        config["pipeline_config"] = definition.get_metadata()
    return create_provider(definition.provider_type, definition.driver_type, config)


def _auth_fields(definition: ProviderDefinitionModel) -> list[str]:
    return [field["key"] for field in definition.get_fields() if field.get("category") == "auth" and field.get("key")]


def _has_values(config: dict, keys: list[str]) -> bool:
    return any(str(config.get(key) or "").strip() for key in keys)


def has_captcha_configured(provider_key: str, extra: dict) -> bool:
    if provider_key == "manual":
        return True
    definition = ProviderDefinitionsRepository().get_by_key("captcha", provider_key)
    if definition is None:
        return False
    auth_fields = _auth_fields(definition)
    config = ProviderSettingsRepository().resolve_runtime_settings("captcha", provider_key, extra)
    return not auth_fields or _has_values(config, auth_fields)


def create_captcha_solver(provider_key: str, extra: dict) -> BaseCaptcha:
    if provider_key == "manual":
        return create_provider("captcha", "manual", extra)
    definition = ProviderDefinitionsRepository().get_by_key("captcha", provider_key)
    if definition is None:
        raise RuntimeError(f"验证码 provider 不存在: {provider_key}")
    config = ProviderSettingsRepository().resolve_runtime_settings("captcha", provider_key, extra)
    return create_configured_provider(definition, config)


def enabled_captcha_keys() -> list[str]:
    return [definition.provider_key for _, definition in ProviderSettingsRepository().list_enabled("captcha")]


def default_mailbox_key() -> str:
    return ProviderSettingsRepository().get_default_provider_key("mailbox")


def create_mailbox(provider: str = "", extra: dict | None = None, proxy: str | None = None) -> BaseMailbox:
    definitions = ProviderDefinitionsRepository()
    settings = ProviderSettingsRepository()
    provider_key = str(provider or default_mailbox_key()).strip()
    if not provider_key:
        raise RuntimeError("未选择邮箱 provider，请先在设置页配置并启用默认邮箱 provider")
    definition = definitions.get_by_key("mailbox", provider_key)
    if definition is None:
        raise RuntimeError(f"邮箱 provider 不存在: {provider_key}")
    options = dict(extra or {})
    fallbacks = options.get("mail_provider_fallbacks")
    if isinstance(fallbacks, str):
        fallbacks = fallbacks.split(",")
    explicit = []
    if isinstance(fallbacks, (list, tuple, set)):
        explicit = [str(key).strip() for key in fallbacks if key and str(key).strip()]
    enabled = [
        item.provider_key for _, item in settings.list_enabled("mailbox") if item.driver_type != "laoudo_api"
    ]
    providers: list[tuple[str, BaseMailbox]] = []
    for key in dict.fromkeys([provider_key, *explicit, *enabled]):
        current = definition if key == provider_key else definitions.get_by_key("mailbox", key)
        if current is None:
            continue
        try:
            config = settings.resolve_runtime_settings("mailbox", key, options)
            providers.append((key, create_configured_provider(current, {**config, "proxy": proxy})))
        except Exception as exc:
            if key == provider_key:
                raise RuntimeError(f"邮箱 provider {key} 初始化失败: {exc}") from exc
            logger.warning("邮箱 provider %s 初始化失败，已跳过: %s", key, exc)
    return providers[0][1] if len(providers) == 1 else FallbackMailbox(providers)


def create_saved_mailbox(provider_key: str) -> BaseMailbox:
    """Load one mailbox for an existing account's provider resource."""
    definition = ProviderDefinitionsRepository().get_by_key("mailbox", provider_key)
    if definition is None:
        raise RuntimeError(f"邮箱 provider 不存在: {provider_key}")
    config = ProviderSettingsRepository().resolve_runtime_settings("mailbox", provider_key)
    return create_configured_provider(definition, config)


def _outlook_mailbox_account_from_platform_account(account) -> MailboxAccount | None:
    extra = dict(getattr(account, "extra", {}) or {})
    resources = list(extra.get("provider_resources") or [])
    identity = dict(extra.get("identity") or {})
    if isinstance(identity.get("provider_resource"), dict):
        resources.append(identity["provider_resource"])
    for item in resources:
        if not isinstance(item, dict):
            continue
        provider_name = str(item.get("provider_name") or item.get("provider") or "").strip().lower()
        if provider_name not in {"outlook_email", "outlook_email_api"}:
            continue
        handle = str(item.get("handle") or item.get("email") or getattr(account, "email", "") or "").strip()
        resource_id = str(item.get("resource_identifier") or item.get("account_id") or "").strip()
        if not handle:
            continue
        return MailboxAccount(
            email=handle,
            account_id=resource_id,
            extra={"provider_resource": item},
        )
    return None


def _resolve_outlook_mailbox_for_tagging(shared_mailbox, mailbox_account: MailboxAccount):
    if shared_mailbox is not None:
        if hasattr(shared_mailbox, "mark_registration_success") or hasattr(shared_mailbox, "mark_plus_success"):
            return shared_mailbox
        resolver = getattr(shared_mailbox, "_resolve_mailbox", None)
        if callable(resolver):
            try:
                resolved = resolver(mailbox_account)
                if hasattr(resolved, "mark_registration_success") or hasattr(resolved, "mark_plus_success"):
                    return resolved
            except Exception:
                pass

    try:
        return create_saved_mailbox("outlook_email_api")
    except Exception:
        return None


def mark_outlook_mailbox_event(shared_mailbox, account, event: str, log_fn) -> None:
    mailbox_account = _outlook_mailbox_account_from_platform_account(account)
    if mailbox_account is None:
        return
    mailbox = _resolve_outlook_mailbox_for_tagging(shared_mailbox, mailbox_account)
    if mailbox is None:
        return
    try:
        if event == "registration_success":
            applied = mailbox.mark_registration_success(mailbox_account)
            label = "注册成功"
        elif event == "plus_success":
            applied = mailbox.mark_plus_success(mailbox_account)
            label = "Plus 开通成功"
        else:
            return
        if applied:
            log_fn(f"outlookEmail {label}后已打标签: {', '.join(applied)}")
    except Exception as exc:
        log_fn(f"outlookEmail 自动打标签失败（忽略）: {exc}", level="warning")


def _create_vision_provider(definition: ProviderDefinitionModel, config: dict) -> BaseVision:
    provider = create_configured_provider(definition, config)
    provider.provider_key = definition.provider_key
    return provider


def create_vision_solver(provider_key: str, extra: dict | None = None) -> BaseVision:
    definition = ProviderDefinitionsRepository().get_by_key("vision", provider_key)
    if definition is None:
        raise RuntimeError(f"Vision provider missing: {provider_key}")
    config = ProviderSettingsRepository().resolve_runtime_settings("vision", provider_key, extra)
    return _create_vision_provider(definition, config)


def list_enabled_vision_providers(extra: dict) -> list[BaseVision]:
    providers = []
    settings = ProviderSettingsRepository()
    for _, definition in settings.list_enabled("vision"):
        config = settings.resolve_runtime_settings("vision", definition.provider_key, extra)
        fields = _auth_fields(definition) or [field["key"] for field in definition.get_fields() if field.get("key")]
        if not _has_values(config, fields):
            continue
        try:
            providers.append(_create_vision_provider(definition, config))
        except Exception:
            logger.debug("Vision provider %s initialization failed", definition.provider_key, exc_info=True)
    return sorted(providers, key=lambda provider: (provider.priority, provider.provider_key))


def create_proxy_provider(provider_key: str, overrides: dict | None = None) -> BaseProxyProvider:
    definition = ProviderDefinitionsRepository().get_by_key("proxy", provider_key)
    if definition is None:
        raise RuntimeError(f"未知的代理 provider: {provider_key}")
    config = ProviderSettingsRepository().resolve_runtime_settings("proxy", provider_key, overrides)
    return create_configured_provider(definition, config)


def get_dynamic_proxy() -> str | None:
    for setting, definition in ProviderSettingsRepository().list_enabled("proxy"):
        try:
            provider = create_configured_provider(definition, {**setting.get_config(), **setting.get_auth()})
            if proxy := provider.get_proxy():
                return proxy
        except Exception:
            logger.debug("Proxy provider %s failed", definition.provider_key, exc_info=True)
    return None


proxy_pool = ProxyPool(get_dynamic_proxy)


def resolve_sms_provider(extra: dict) -> tuple[ProviderDefinitionModel | None, dict]:
    settings = ProviderSettingsRepository()
    key = str(extra.get("sms_provider") or settings.get_default_provider_key("sms") or "").strip()
    if not key:
        return None, dict(extra)
    definition = ProviderDefinitionsRepository().get_by_key("sms", key)
    if definition is None:
        raise RuntimeError(f"未知的接码 provider: {key}")
    return definition, settings.resolve_runtime_settings("sms", key, extra)


def create_sms_driver(driver_type: str, config: dict) -> BaseSmsProvider:
    return create_provider("sms", driver_type, config)


class PhoneCallbackContext(Protocol):
    platform_name: str

    @property
    def proxy(self) -> str | None: ...

    @property
    def extra(self) -> dict[str, Any]: ...

    def log(self, message: str) -> None: ...


def build_phone_callbacks(ctx: PhoneCallbackContext):
    definition, config = resolve_sms_provider(ctx.extra)
    if definition is None:
        ctx.log("[SMS] 未配置 SMS provider，phone_callback=None")
        return None, None
    auth_fields = _auth_fields(definition)
    if auth_fields and not _has_values(config, auth_fields):
        ctx.log(f"[SMS] provider={definition.provider_key} 未配置认证字段，phone_callback=None")
        return None, None
    if ctx.proxy and not str(config.get("sms_proxy") or config.get("proxy") or "").strip():
        config["sms_proxy"] = ctx.proxy
    driver = definition.driver_type
    prefix = driver.removesuffix("_api")
    country = str(
        config.get("sms_country") or config.get(f"{prefix}_country") or config.get(f"{prefix}_default_country") or ""
    ).strip()
    service = str(
        config.get("sms_service") or config.get(f"{prefix}_service") or config.get(f"{prefix}_default_service") or ""
    ).strip() or ctx.platform_name
    ctx.log(f"[SMS] phone_callback 已就绪: provider={definition.provider_key} service={service} country={country or 'default'}")
    controller = PhoneCallbackController(
        driver, service=service, country=country, log_fn=ctx.log,
        provider_factory=lambda: create_configured_provider(definition, config),
    )
    return controller, controller.cleanup


def is_herosms_phone_cache_alive(config: dict) -> tuple[bool, dict]:
    if not str(config.get("herosms_api_key") or "").strip():
        return False, {"alive": False}
    provider = create_sms_driver("herosms_api", config)
    info = provider.get_reuse_info()
    return bool(info.get("alive")), info
