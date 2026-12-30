"""验证码解决器基类 — 具体实现已迁移到 providers/captcha/"""
from abc import ABC, abstractmethod


class BaseCaptcha(ABC):
    def ensure_ready(self) -> None:
        """Prepare any resources needed by the provider."""

    @abstractmethod
    def solve_turnstile(self, page_url: str, site_key: str) -> str:
        """返回 Turnstile token"""
        ...

    @abstractmethod
    def solve_image(self, image_b64: str) -> str:
        """返回图片验证码文字"""
        ...
