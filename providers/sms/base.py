"""SMS verification contracts and phone callback lifecycle."""
from __future__ import annotations

import logging
from abc import ABC, abstractmethod
from contextlib import ExitStack, nullcontext
from dataclasses import dataclass, field
from typing import Callable

logger = logging.getLogger(__name__)


@dataclass
class SmsActivation:
    """Represents an active phone number rental."""
    activation_id: str
    phone_number: str
    country: str = ""
    metadata: dict = field(default_factory=dict)


class BaseSmsProvider(ABC):
    """Base class for SMS verification code providers."""

    api_key: str = ""
    default_service: str = ""
    default_country: str = ""
    auto_report_success_on_code = True

    @abstractmethod
    def get_number(self, *, service: str, country: str = "") -> SmsActivation:
        """Rent a phone number for the given service."""
        ...

    @abstractmethod
    def get_code(self, activation_id: str, *, timeout: int = 120) -> str:
        """Wait for and return the SMS verification code."""
        ...

    @abstractmethod
    def cancel(self, activation_id: str) -> bool:
        """Cancel/release an activation. Returns True on success."""
        ...

    def report_success(self, activation_id: str) -> bool:
        """Report that the code was used successfully (optional)."""
        return True

    def set_resend_callback(self, callback: Callable[[], None] | None) -> None:
        """Optional hook used by providers that can request upstream resend."""
        return None

    def mark_code_failed(self, activation_id: str, reason: str = "") -> None:
        """Optional hook used when the target service rejects a received code."""
        return None

    def mark_send_failed(self, activation_id: str, reason: str = "") -> None:
        """Optional hook used when the target service rejects the rented phone."""
        return None

    def mark_send_succeeded(self, activation_id: str) -> None:
        """Optional hook used when the target service accepts the rented phone."""
        return None

    def get_reuse_info(self) -> dict:
        """Return provider-specific reuse state for task scheduling."""
        return {}

    def verification_session(self):
        """Hold any provider resource needed from number rental through verification."""
        return nullcontext()

    def rent_for_verification(self, *, service: str, country: str, log: Callable[[str], None]) -> SmsActivation:
        return self.get_number(service=service, country=country)

    def get_balance(self) -> float:
        raise NotImplementedError(f"{self.__class__.__name__} 暂不支持 get_balance()")

    def get_countries(self) -> list:
        raise NotImplementedError(f"{self.__class__.__name__} 暂不支持 get_countries()")

    def get_services(self, country: str | int | None = None, lang: str = "cn") -> list:
        raise NotImplementedError(f"{self.__class__.__name__} 暂不支持 get_services()")

    def get_prices(self, service: str | None = None, country: str | int | None = None) -> dict:
        raise NotImplementedError(f"{self.__class__.__name__} 暂不支持 get_prices()")

    def get_top_countries(self, service: str | None = None) -> list[dict]:
        raise NotImplementedError(f"{self.__class__.__name__} 暂不支持 get_top_countries()")

    def get_best_country(self, service: str | None = None, *, min_stock: int = 20, max_price: float = 0) -> str | None:
        raise NotImplementedError(f"{self.__class__.__name__} 暂不支持 get_best_country()")


class PhoneCallbackController:
    """Callable phone callback with optional lifecycle hooks for advanced providers."""

    def __init__(
        self, provider_key: str, *, provider_factory: Callable[[], BaseSmsProvider],
        service: str, country: str = "", log_fn=None,
    ):
        self.provider_key = provider_key
        self.provider_factory = provider_factory
        self.service = service
        self.country = country
        self.log = log_fn or logger.info
        self.provider: BaseSmsProvider | None = None
        self.activation: SmsActivation | None = None
        self.phase = "need_number"
        self.completed = False
        self._session = ExitStack()
        self.awaiting_external_success = False

    def _provider(self) -> BaseSmsProvider:
        if self.provider is None:
            self.provider = self.provider_factory()
        return self.provider

    def __call__(self) -> str:
        provider = self._provider()
        if self.phase == "need_number":
            try:
                self._session.enter_context(provider.verification_session())
                self.log(f"已进入 add_phone，准备租用手机号: provider={self.provider_key} service={self.service} country={self.country or 'default'}")
                self.activation = provider.rent_for_verification(service=self.service, country=self.country, log=self.log)
            except BaseException:
                self._session.close()
                raise
            self.phase = "need_code"
            reused = bool((self.activation.metadata or {}).get("reused"))
            reuse_label = "复用号码" if reused else "新号码"
            self.log(f"已成功租到号码({reuse_label}): {self.activation.phone_number} (activation_id={self.activation.activation_id})")
            return self.activation.phone_number

        if self.phase == "need_code" and self.activation:
            self.log(f"等待短信验证码... (activation_id={self.activation.activation_id})")
            code = provider.get_code(self.activation.activation_id, timeout=180)
            if code:
                self.log(f"收到验证码: {code}")
                if getattr(provider, "auto_report_success_on_code", True):
                    self.report_success()
                else:
                    self.awaiting_external_success = True
            else:
                self.log(f"⚠️ 未收到验证码: activation_id={self.activation.activation_id}")
            return code
        return ""

    def set_resend_callback(self, callback: Callable[[], None] | None) -> None:
        if self.provider is not None:
            self.provider.set_resend_callback(callback)
        else:
            original_provider = self._provider()
            original_provider.set_resend_callback(callback)

    def mark_code_failed(self, reason: str = "") -> None:
        if self.activation and self.provider:
            hook = getattr(self.provider, "mark_code_failed", None)
            if callable(hook):
                hook(self.activation.activation_id, reason=reason)
            self.phase = "need_code"
            self.awaiting_external_success = False

    def mark_send_failed(self, reason: str = "") -> None:
        if self.activation and self.provider:
            hook = getattr(self.provider, "mark_send_failed", None)
            if callable(hook):
                hook(self.activation.activation_id, reason=reason)
            self.awaiting_external_success = False

    def mark_send_succeeded(self) -> None:
        if self.activation and self.provider:
            hook = getattr(self.provider, "mark_send_succeeded", None)
            if callable(hook):
                hook(self.activation.activation_id)

    def report_success(self) -> None:
        if self.activation and self.provider and not self.completed:
            self.provider.report_success(self.activation.activation_id)
            self.completed = True
            self.phase = "done"
            self.awaiting_external_success = False
            self.log(f"短信验证成功，已标记号码完成使用: activation_id={self.activation.activation_id}")
        self._session.close()

    def cleanup(self) -> None:
        if self.activation and not self.completed:
            try:
                provider = self._provider()
                if self.awaiting_external_success and not getattr(provider, "auto_report_success_on_code", True):
                    self.report_success()
                else:
                    provider.cancel(self.activation.activation_id)
                    self.log(f"已释放未使用号码: activation_id={self.activation.activation_id}")
            except Exception:
                pass
        self._session.close()
