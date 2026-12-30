from core.base_sms import HERO_SMS_DEFAULT_COUNTRY, HERO_SMS_DEFAULT_SERVICE, HeroSmsProvider, SmsBowerProvider
from infrastructure.provider_settings_repository import ProviderSettingsRepository


def create_provider(name: str, *, api_key: str = "", service: str = "", country: str = "", proxy: str = "") -> HeroSmsProvider:
    saved = ProviderSettingsRepository().resolve_runtime_settings("sms", f"{name}_api")
    provider_type = {"herosms": HeroSmsProvider, "smsbower": SmsBowerProvider}[name]
    saved_service = saved.get("sms_service")
    saved_country = saved.get("sms_country")
    if name == "smsbower":
        saved_service = saved_service or saved.get("smsbower_service")
        saved_country = saved_country or saved.get("smsbower_country")
    try:
        max_price = float(saved.get(f"{name}_max_price"))
    except (TypeError, ValueError):
        max_price = -1
    return provider_type(
        api_key=str(api_key or saved.get(f"{name}_api_key") or "").strip(),
        default_service=str(service or saved_service or HERO_SMS_DEFAULT_SERVICE),
        default_country=str(country or saved_country or HERO_SMS_DEFAULT_COUNTRY),
        max_price=max_price,
        proxy=str(proxy or saved.get("sms_proxy") or saved.get("proxy") or "") or None,
    )
