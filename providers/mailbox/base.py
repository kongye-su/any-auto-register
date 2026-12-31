"""邮箱池基类 - 抽象临时邮箱/收件服务"""
import re
import time
from abc import ABC, abstractmethod
from collections.abc import Iterable

from providers.mailbox._utils import extract_verification_link
from dataclasses import dataclass


@dataclass
class MailboxAccount:
    email: str
    account_id: str = ""
    extra: dict = None  # 平台额外信息


class MailboxContextError(RuntimeError):
    pass


class BaseMailbox(ABC):
    supports_fallback: bool = True
    poll_interval = 3
    code_pattern = r'(?<!#)(?<!\d)(\d{6})(?!\d)'

    @abstractmethod
    def get_email(self) -> MailboxAccount:
        """获取一个可用邮箱"""
        ...

    @abstractmethod
    def get_current_ids(self, account: MailboxAccount) -> set:
        """返回当前邮件 ID 集合（用于过滤旧邮件）"""
        ...

    def _fetch_messages(self, account: MailboxAccount) -> list[tuple[str, str]]:
        raise NotImplementedError

    def _iter_new_messages(self, account: MailboxAccount, seen: set[str], keyword: str = "") -> Iterable[tuple[str, str]]:
        for message_id, text in self._fetch_messages(account):
            if not message_id or message_id in seen:
                continue
            seen.add(message_id)
            yield message_id, text

    @staticmethod
    def _matches_message_keyword(text: str, keyword: str) -> bool:
        return not keyword or keyword.lower() in text.lower()

    @staticmethod
    def _verification_code(text: str, code_pattern: str) -> str:
        match = re.search(code_pattern, text)
        if not match:
            return ""
        return match.group(1) if match.groups() else match.group(0)

    def _extract_code(self, text: str, code_pattern: str) -> str:
        redacted = re.sub(r"[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}", " ", text)
        return self._verification_code(redacted, code_pattern)

    def wait_for_code(self, account: MailboxAccount, keyword: str = "",
                      timeout: int = 120, before_ids: set = None,
                      code_pattern: str = None) -> str:
        seen = set(before_ids or ())
        pattern = code_pattern or self.code_pattern
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            try:
                for _, text in self._iter_new_messages(account, seen, keyword):
                    if not self._matches_message_keyword(text, keyword or getattr(self, "default_keyword", "")):
                        continue
                    if code := self._extract_code(text, pattern):
                        return code
            except Exception:
                pass
            time.sleep(min(self.poll_interval, max(0, deadline - time.monotonic())))
        raise TimeoutError(f"等待验证码超时 ({timeout}s)")

    def wait_for_link(self, account: MailboxAccount, keyword: str = "",
                      timeout: int = 120, before_ids: set = None) -> str:
        seen = set(before_ids or ())
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            try:
                for _, text in self._iter_new_messages(account, seen, keyword):
                    if link := extract_verification_link(text, keyword):
                        return link
            except Exception:
                pass
            time.sleep(min(self.poll_interval, max(0, deadline - time.monotonic())))
        raise TimeoutError(f"等待验证链接超时 ({timeout}s)")

    def on_registration_event(self, account: MailboxAccount, event: str) -> list[str]:
        return []


class FallbackMailbox(BaseMailbox):
    """按顺序尝试多个 provider，创建邮箱成功后固定使用同一 provider 收件。"""

    def __init__(self, providers: list[tuple[str, 'BaseMailbox']]):
        self.providers = [(str(key or "").strip(), mailbox) for key, mailbox in providers if str(key or "").strip() and mailbox]
        self._accounts: dict[str, BaseMailbox] = {}

    @staticmethod
    def _inject_provider_metadata(account: MailboxAccount, provider_key: str) -> MailboxAccount:
        account.extra = dict(account.extra or {})
        account.extra["mailbox_provider_key"] = provider_key
        provider_resource = dict((account.extra.get("provider_resource") or {}))
        if provider_resource and not provider_resource.get("provider_name"):
            provider_resource["provider_name"] = provider_key
            account.extra["provider_resource"] = provider_resource
        return account

    def _resolve_mailbox(self, account: MailboxAccount) -> BaseMailbox:
        provider_key = str((account.extra or {}).get("mailbox_provider_key") or "").strip()
        if provider_key:
            for key, mailbox in self.providers:
                if key == provider_key:
                    return mailbox
        mailbox = self._accounts.get(str(account.email or "").strip())
        if mailbox is not None:
            return mailbox
        raise MailboxContextError(f"未找到邮箱 provider 上下文: {account.email}")

    def get_email(self) -> MailboxAccount:
        errors: list[str] = []
        for provider_key, mailbox in self.providers:
            try:
                print(f"[Mailbox] 尝试 provider: {provider_key}")
                account = mailbox.get_email()
                self._accounts[str(account.email or "").strip()] = mailbox
                self._inject_provider_metadata(account, provider_key)
                print(f"[Mailbox] 使用 provider 成功: {provider_key} -> {account.email}")
                return account
            except Exception as exc:
                message = str(exc).strip() or exc.__class__.__name__
                errors.append(f"{provider_key}: {message}")
                print(f"[Mailbox] provider 失败: {provider_key} -> {message}")
                continue
        raise RuntimeError("所有邮箱 provider 均创建失败: " + " | ".join(errors))

    def get_current_ids(self, account: MailboxAccount) -> set:
        return self._resolve_mailbox(account).get_current_ids(account)

    def wait_for_code(self, account: MailboxAccount, keyword: str = "",
                      timeout: int = 120, before_ids: set = None,
                      code_pattern: str = None) -> str:
        return self._resolve_mailbox(account).wait_for_code(
            account,
            keyword=keyword,
            timeout=timeout,
            before_ids=before_ids,
            code_pattern=code_pattern,
        )

    def wait_for_link(self, account: MailboxAccount, keyword: str = "",
                      timeout: int = 120, before_ids: set = None) -> str:
        return self._resolve_mailbox(account).wait_for_link(
            account,
            keyword=keyword,
            timeout=timeout,
            before_ids=before_ids,
        )

    def on_registration_event(self, account: MailboxAccount, event: str) -> list[str]:
        return self._resolve_mailbox(account).on_registration_event(account, event)
