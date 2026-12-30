"""SmsBowerProvider SMS driver."""
from __future__ import annotations

from contextlib import nullcontext

import requests

from providers.sms.herosms import HeroSmsProvider
from providers.registry import register_provider


@register_provider("sms", "smsbower_api")
class SmsBowerProvider(HeroSmsProvider):
    """SMSBower provider — API 兼容 HeroSMS，仅 base URL 不同。"""

    BASE_URL = "https://smsbower.page/stubs/handler_api.php"
    config_prefix = "smsbower"

    def verification_session(self):
        return nullcontext()

    def _request(self, params: dict, *, needs_key: bool = True, timeout: int = 30) -> requests.Response:
        # SMSBower 所有接口都需要 api_key（包括 getServicesList、getCountries）
        payload = dict(params)
        if needs_key or self.api_key:
            payload["api_key"] = self.api_key
        resp = requests.get(self.BASE_URL, params=payload, timeout=timeout, proxies=self.proxies)
        resp.raise_for_status()
        return resp
