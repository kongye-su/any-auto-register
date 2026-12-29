"""Instant Mail provider registration."""
from core.base_mailbox import InstantMailMailbox  # noqa: F401
from providers.registry import register_provider

register_provider("mailbox", "instant_mail_api")(InstantMailMailbox)
