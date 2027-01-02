"""平台插件注册表 — 导入时自动扫描加载 platforms/*/plugin.py。"""
from __future__ import annotations

import importlib
import pkgutil
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .base import BasePlatform

_registry: dict[str, type[BasePlatform]] = {}


def register(cls: type[BasePlatform]):
    """装饰器：注册平台插件"""
    _registry[cls.name] = cls
    return cls


def get(name: str) -> type[BasePlatform]:
    if name not in _registry:
        raise KeyError(f"平台 '{name}' 未注册，已注册: {list(_registry.keys())}")
    return _registry[name]


def normalize_platform_plan(name: str, value: object) -> str:
    platform_cls = _registry.get(name)
    if platform_cls is None:
        return "unknown"
    return platform_cls.normalize_plan(value)


def list_platforms() -> list[dict]:
    return [
        {
            "name": cls.name,
            "display_name": cls.display_name,
            "version": cls.version,
            "allowed_plans": list(cls.allowed_plans),
            "supported_executors": list(cls.supported_executors),
            "supported_identity_modes": list(cls.supported_identity_modes),
            "supported_oauth_providers": list(cls.supported_oauth_providers),
            "capabilities": [spec.id for spec in cls.actions] or list(getattr(cls, "capabilities", ())),
        }
        for cls in _registry.values()
    ]


def _load_all() -> None:
    for _finder, name, ispkg in pkgutil.iter_modules(__path__, __name__ + "."):
        if not ispkg or name.endswith(".executors"):
            continue
        try:
            importlib.import_module(f"{name}.plugin")
        except ModuleNotFoundError:
            pass


# Defined after registry helpers so plugin imports resolve `from platforms import register`.
_load_all()

__all__ = ["register", "get", "normalize_platform_plan", "list_platforms"]
