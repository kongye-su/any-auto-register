from __future__ import annotations

from typing import Any, Callable

from app.platforms.platform_env import PlatformEnv
from app.providers import provider_factory
from core.identity import IdentityMaterial
from db.config_store import config_store as config_store  # shortcut: GitHub fixtures patch this path, remove after Wave 7.
from platforms.base import BasePlatform, MailboxProtocol
from platforms.registration import RegistrationEnvProtocol


class RegistrationEnv(PlatformEnv):
    def __init__(
        self,
        platform: BasePlatform,
        *,
        identity: IdentityMaterial,
        password: str | None,
        mailbox: MailboxProtocol | None = None,
        phone_callbacks_factory: Callable[[RegistrationEnvProtocol], tuple] | None = None,
        **env_options: Any,
    ):
        super().__init__(protocol_captcha_order=platform.protocol_captcha_order, **env_options)
        self._phone_callbacks_factory = phone_callbacks_factory or provider_factory.build_phone_callbacks
        self._phone_callback = None
        self.platform_name = platform.name
        self.platform_display_name = platform.display_name
        self.headless = self.executor_type == "headless"
        self.email = identity.email
        self.password = password
        self.identity = identity
        self.mailbox = mailbox
        self.oauth_provider = identity.oauth_provider
        self.chrome_user_data_dir = identity.chrome_user_data_dir
        self.chrome_cdp_url = identity.chrome_cdp_url

    def timeout(self, *keys: str, default: int) -> int:
        for key in keys:
            value = self.extra.get(key)
            if value not in (None, ""):
                return int(value)
        return int(default)

    def otp_callback(
        self, *, keyword: str = "", timeout: int | None = None, code_pattern: str | None = None,
        wait_message: str = "等待验证码...", success_label: str = "验证码",
    ) -> Callable[[], str | None] | None:
        mailbox, account = self.mailbox, self.identity.mailbox_account
        if not mailbox or not account:
            return None

        def wait() -> str | None:
            self.log(wait_message)
            options = {"keyword": keyword, "before_ids": self.identity.before_ids}
            if timeout is not None:
                options["timeout"] = timeout
            if code_pattern:
                options["code_pattern"] = code_pattern
            code = mailbox.wait_for_code(account, **options)
            if code:
                self.log(f"{success_label}: {code}")
            return code

        return wait

    def wait_otp(self, **kwargs: Any) -> str | None:
        callback = self.otp_callback(**kwargs)
        return callback() if callback else None

    def link_callback(
        self, *, keyword: str = "", timeout: int | None = None, wait_message: str = "等待验证链接邮件...",
        success_label: str = "验证链接", preview_chars: int = 80,
    ) -> Callable[[], str | None] | None:
        mailbox, account = self.mailbox, self.identity.mailbox_account
        if not mailbox or not account:
            return None

        def wait() -> str | None:
            self.log(wait_message)
            options = {"keyword": keyword, "before_ids": mailbox.get_current_ids(account)}
            if timeout is not None:
                options["timeout"] = timeout
            link = mailbox.wait_for_link(account, **options)
            if link:
                preview = link if len(link) <= preview_chars else f"{link[:preview_chars]}..."
                self.log(f"{success_label}: {preview}")
            return link

        return wait

    def wait_link(self, **kwargs: Any) -> str | None:
        callback = self.link_callback(**kwargs)
        return callback() if callback else None

    def phone_callback(self) -> Callable[..., str] | None:
        if self._phone_callbacks_factory is not None:
            callback, cleanup = self._phone_callbacks_factory(self)
            if cleanup:
                self._resources.callback(cleanup)
            self._phone_callback = callback
            self._phone_callbacks_factory = None
        return self._phone_callback
