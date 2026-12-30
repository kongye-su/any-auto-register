"""HeroSMS provider registration."""
from core.base_sms import HeroSmsProvider
from providers.registry import register_provider

register_provider("sms", "herosms_api")(HeroSmsProvider)
