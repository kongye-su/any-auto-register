from infrastructure.provider_factory import create_sms_driver
from infrastructure.provider_settings_repository import ProviderSettingsRepository
from providers.sms.herosms import HeroSmsProvider


_SMS_PROVIDER_KEYS = {"herosms": "herosms", "smsbower": "smsbower_api"}


def create_provider(name: str, *, api_key: str = "", service: str = "", country: str = "", proxy: str = "") -> HeroSmsProvider:
    provider_key = _SMS_PROVIDER_KEYS[name]
    config = ProviderSettingsRepository().resolve_runtime_settings("sms", provider_key)
    overrides = {f"{name}_api_key": api_key, "sms_service": service, "sms_country": country, "sms_proxy": proxy}
    config.update({key: value for key, value in overrides.items() if value})
    return create_sms_driver(f"{name}_api", config)
