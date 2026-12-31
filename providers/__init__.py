"""Unified provider plugin registry — auto-discovery on import + factory.

Usage::

    from providers import register_provider, create_provider

    @register_provider("captcha", "yescaptcha_api")
    class YesCaptcha(BaseCaptcha):
        @classmethod
        def from_config(cls, config: dict) -> 'YesCaptcha':
            ...

    instance = create_provider("captcha", "yescaptcha_api", config)
"""
from __future__ import annotations

import importlib
import logging
import pkgutil
from typing import Any

logger = logging.getLogger(__name__)

_registry: dict[str, dict[str, type]] = {
    "mailbox": {},
    "captcha": {},
    "sms": {},
    "proxy": {},
    "vision": {},
}


def register_provider(provider_type: str, driver_type: str):
    """Decorator that registers a provider class in the global registry."""
    def decorator(cls):
        _registry.setdefault(provider_type, {})[driver_type] = cls
        return cls
    return decorator


def get_provider_class(provider_type: str, driver_type: str) -> type | None:
    """Look up a registered provider class. Returns *None* if not found."""
    return _registry.get(provider_type, {}).get(driver_type)


def create_provider(provider_type: str, driver_type: str, config: dict) -> Any:
    """Unified factory — create a provider instance from config via ``from_config``."""
    cls = get_provider_class(provider_type, driver_type)
    if cls is None:
        raise ValueError(f"未注册的 provider: {provider_type}/{driver_type}")
    factory = getattr(cls, "from_config", None)
    if factory is None:
        raise TypeError(f"{cls.__name__} 缺少 from_config 类方法")
    return factory(config)


def list_registered(provider_type: str) -> dict[str, type]:
    """Return ``{driver_type: cls}`` for a given provider type."""
    return dict(_registry.get(provider_type, {}))


def _load_all() -> None:
    import providers.captcha
    import providers.mailbox
    import providers.proxy
    import providers.sms
    import providers.vision

    for package in (providers.captcha, providers.proxy, providers.sms, providers.mailbox, providers.vision):
        for _finder, name, _ispkg in pkgutil.iter_modules(
            package.__path__, package.__name__ + "."
        ):
            if name.endswith(".base"):
                continue
            try:
                importlib.import_module(name)
            except Exception as exc:  # noqa: BLE001
                logger.warning("Failed to load provider module %s: %s", name, exc)


# Defined after registry helpers so driver imports resolve `from providers import register_provider`.
_load_all()

__all__ = [
    "register_provider",
    "get_provider_class",
    "create_provider",
    "list_registered",
]
