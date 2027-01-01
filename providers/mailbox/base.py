"""邮箱池基类 - 抽象临时邮箱/收件服务"""
import re
import time
from abc import ABC, abstractmethod
from collections.abc import Iterator
from dataclasses import dataclass, field

from providers.mailbox._utils import extract_verification_link


@dataclass
class MailboxAccount:
    email: str
    external_id: str = ""
    extra: dict = field(default_factory=dict)


@dataclass
class MailboxMessageSummary:
    id: str
    subject: str = ""
    sender: str = ""
    received_at: str | None = None
    preview: str = ""


@dataclass
class MailboxMessageDetail(MailboxMessageSummary):
    to: str = ""
    body_text: str = ""
    body_html: str = ""
    metadata: dict = field(default_factory=dict)


@dataclass
class MailboxMessagePage:
    items: list[MailboxMessageSummary] = field(default_factory=list)
    has_more: bool = False
    next_cursor: str | None = None
    is_complete: bool = True


class MailboxMessageNotFoundError(LookupError):
    pass


class MailboxContextError(RuntimeError):
    pass


class BaseMailbox(ABC):
    supports_fallback: bool = True
    poll_interval = 3
    code_pattern = r'(?<!#)(?<!\d)(\d{6})(?!\d)'

    @abstractmethod
    def acquire_mailbox(self) -> MailboxAccount:
        """获取一个可用邮箱"""
        ...

    @abstractmethod
    def list_messages(self, account: MailboxAccount, *, limit: int = 20,
                      cursor: str | None = None) -> MailboxMessagePage:
        """单次查询邮件摘要，不拉取详情。"""
        ...

    @abstractmethod
    def get_message(self, account: MailboxAccount, message_id: str) -> MailboxMessageDetail:
        """读取单封邮件，找不到时抛出 MailboxMessageNotFoundError。"""
        ...

    def get_current_ids(self, account: MailboxAccount) -> set[str]:
        """返回当前邮件 ID 集合（用于过滤旧邮件）。"""
        return {item.id for item in self.list_messages(account, limit=100).items if item.id}

    def _poll_matching_messages(
        self, account: MailboxAccount, keyword: str, timeout: int, before_ids: set[str] | None,
    ) -> Iterator[tuple[MailboxMessageDetail, str]]:
        seen = set(before_ids or ())
        keyword = keyword.lower()
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            try:
                page = self.list_messages(account)
            except Exception:
                pass
            else:
                for item in page.items:
                    if not item.id or item.id in seen:
                        continue
                    if time.monotonic() >= deadline:
                        return
                    try:
                        detail = self.get_message(account, item.id)
                    except Exception:
                        # Leave failed detail reads eligible for a retry on the next poll.
                        continue
                    seen.add(item.id)
                    text = "\n".join((detail.subject, detail.sender, detail.preview,
                                      detail.body_text, detail.body_html))
                    summary = "\n".join((item.subject, item.sender, item.preview))
                    if not keyword or keyword in text.lower() or keyword in summary.lower():
                        yield detail, text
            time.sleep(min(self.poll_interval, max(0, deadline - time.monotonic())))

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
                      timeout: int = 120, before_ids: set[str] | None = None,
                      code_pattern: str | None = None) -> str:
        keyword = keyword or getattr(self, "default_keyword", "")
        pattern = code_pattern or self.code_pattern
        for detail, text in self._poll_matching_messages(account, keyword, timeout, before_ids):
            if code := detail.metadata.get("verification_code"):
                return str(code)
            if code := self._extract_code(text, pattern):
                return code
        raise TimeoutError(f"等待验证码超时 ({timeout}s)")

    def wait_for_link(self, account: MailboxAccount, keyword: str = "",
                      timeout: int = 120, before_ids: set[str] | None = None) -> str:
        for _, text in self._poll_matching_messages(account, keyword, timeout, before_ids):
            if link := extract_verification_link(text):
                return link
        raise TimeoutError(f"等待验证链接超时 ({timeout}s)")

    def on_registration_event(self, account: MailboxAccount, event: str) -> list[str]:
        return []


class FallbackMailbox(BaseMailbox):
    """按顺序尝试多个 provider，创建邮箱成功后固定使用同一 provider 收件。"""

    def __init__(self, providers: list[tuple[str, BaseMailbox]]):
        self.providers = list(providers)

    def _resolve_mailbox(self, account: MailboxAccount) -> BaseMailbox:
        provider_key = account.extra.get("mailbox_provider_key")
        for key, mailbox in self.providers:
            if key == provider_key:
                return mailbox
        raise MailboxContextError(f"未找到邮箱 provider 上下文: {account.email}")

    def acquire_mailbox(self) -> MailboxAccount:
        errors: list[str] = []
        for provider_key, mailbox in self.providers:
            print(f"[Mailbox] 尝试 provider: {provider_key}")
            try:
                account = mailbox.acquire_mailbox()
            except Exception as exc:
                message = str(exc).strip() or exc.__class__.__name__
                errors.append(f"{provider_key}: {message}")
                print(f"[Mailbox] provider 失败: {provider_key} -> {message}")
                continue
            account.extra = {**account.extra, "mailbox_provider_key": provider_key}
            print(f"[Mailbox] 使用 provider 成功: {provider_key} -> {account.email}")
            return account
        raise RuntimeError("所有邮箱 provider 均创建失败: " + " | ".join(errors))

    def list_messages(self, account: MailboxAccount, *, limit: int = 20,
                      cursor: str | None = None) -> MailboxMessagePage:
        return self._resolve_mailbox(account).list_messages(account, limit=limit, cursor=cursor)

    def get_message(self, account: MailboxAccount, message_id: str) -> MailboxMessageDetail:
        return self._resolve_mailbox(account).get_message(account, message_id)

    def get_current_ids(self, account: MailboxAccount) -> set[str]:
        return self._resolve_mailbox(account).get_current_ids(account)

    def wait_for_code(self, account: MailboxAccount, keyword: str = "",
                      timeout: int = 120, before_ids: set[str] | None = None,
                      code_pattern: str | None = None) -> str:
        return self._resolve_mailbox(account).wait_for_code(
            account,
            keyword=keyword,
            timeout=timeout,
            before_ids=before_ids,
            code_pattern=code_pattern,
        )

    def wait_for_link(self, account: MailboxAccount, keyword: str = "",
                      timeout: int = 120, before_ids: set[str] | None = None) -> str:
        return self._resolve_mailbox(account).wait_for_link(
            account,
            keyword=keyword,
            timeout=timeout,
            before_ids=before_ids,
        )

    def on_registration_event(self, account: MailboxAccount, event: str) -> list[str]:
        return self._resolve_mailbox(account).on_registration_event(account, event)
