from __future__ import annotations

from app.providers.provider_factory import create_sms_driver
from db.provider_settings_repository import ProviderSettingsRepository
from providers.sms.base import ManagedSmsProvider

_SMS_PROVIDER_KEYS = {"herosms": "herosms", "smsbower": "smsbower_api"}


def create_provider(name: str, *, api_key: str = "", service: str = "", country: str = "", proxy: str = "") -> ManagedSmsProvider:
    provider_key = _SMS_PROVIDER_KEYS[name]
    config = ProviderSettingsRepository().resolve_runtime_settings("sms", provider_key)
    overrides = {f"{name}_api_key": api_key, "sms_service": service, "sms_country": country, "sms_proxy": proxy}
    config.update({key: value for key, value in overrides.items() if value})
    provider = create_sms_driver(f"{name}_api", config)
    if not isinstance(provider, ManagedSmsProvider):
        raise TypeError(f"{type(provider).__name__} does not support settings-page status queries")
    return provider


class MissingSmsApiKey(ValueError):
    pass


def _require_api_key(name: str, **payload):
    provider = create_provider(name, **payload)
    if not provider.api_key:
        label = {"herosms": "HeroSMS", "smsbower": "SMSBower"}[name]
        raise MissingSmsApiKey(f"{label} API Key 未配置")
    return provider


class SmsService:
    def countries(self, name: str) -> dict:
        provider = create_provider(name)
        if name == "smsbower" and not provider.api_key:
            return {"countries": []}
        return {"countries": provider.get_countries()}

    def services(self, name: str, country: str) -> dict:
        provider = create_provider(name, country=country)
        if name == "smsbower" and not provider.api_key:
            return {"services": []}
        return {"services": provider.get_services(country=country or None)}

    def balance(self, name: str, **payload) -> dict:
        return {"balance": _require_api_key(name, **payload).get_balance()}

    def prices(self, name: str, *, service: str, country: str, **payload) -> dict:
        provider = _require_api_key(name, service=service, country=country, **payload)
        return {"prices": provider.get_prices(
            service=service or provider.default_service,
            country=country or provider.default_country,
        )}

    def top_countries(self, *, service: str, top_n: int, **payload) -> dict:
        provider = _require_api_key("herosms", service=service, **payload)
        service = service or provider.default_service
        rows = [row for row in provider.get_top_countries(service=service) if (row.get("count") or 0) > 0]
        return {"countries": rows[:top_n] if top_n > 0 else rows, "service": service}

    def best_country(self, *, service: str, min_stock: int, max_price: float, **payload) -> dict:
        provider = _require_api_key("herosms", service=service, **payload)
        service = service or provider.default_service
        best = provider.get_best_country(service=service, min_stock=min_stock, max_price=max_price)
        detail = None
        if best:
            rows = provider.get_top_countries(service=service)
            detail = next((row for row in rows if str(row.get("country")) == str(best)), None)
        return {"country": best or None, "detail": detail, "service": service}
