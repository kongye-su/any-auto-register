"""平台插件注册表 - 自动扫描 platforms/ 目录加载插件"""
import importlib
import pkgutil
from typing import Dict, Type

from .base import BasePlatform

_registry: Dict[str, Type[BasePlatform]] = {}


def register(cls: Type[BasePlatform]):
    """装饰器：注册平台插件"""
    _registry[cls.name] = cls
    return cls


def load_all():
    """自动扫描并加载 platforms/ 下所有插件"""
    import platforms

    for _finder, name, ispkg in pkgutil.iter_modules(platforms.__path__, platforms.__name__ + "."):
        if not ispkg or name.endswith(".executors"):
            continue
        try:
            importlib.import_module(f"{name}.plugin")
        except ModuleNotFoundError:
            pass


def get(name: str) -> Type[BasePlatform]:
    if name not in _registry:
        raise KeyError(f"平台 '{name}' 未注册，已注册: {list(_registry.keys())}")
    return _registry[name]


def normalize_platform_plan(name: str, value: object) -> str:
    if name not in _registry:
        load_all()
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
            "capabilities": list(cls.capabilities),
        }
        for cls in _registry.values()
    ]
