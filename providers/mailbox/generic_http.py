from core.generic_http_mailbox import GenericHttpMailbox
from providers.registry import register_provider

register_provider("mailbox", "generic_http_mailbox")(GenericHttpMailbox)
