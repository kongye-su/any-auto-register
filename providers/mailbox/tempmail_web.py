"""TempMailWebMailbox email provider."""
from datetime import datetime
from urllib.parse import urlparse

from providers import register_provider
from providers.mailbox._utils import normalize_api_base_url
from providers.mailbox.base import (
    BaseMailbox,
    MailboxAccount,
    MailboxMessageDetail,
    MailboxMessageNotFoundError,
    MailboxMessagePage,
    MailboxMessageSummary,
)

DEFAULT_TEMPMAIL_WEB_BASE_URL = "https://web2.temp-mail.org"


@register_provider("mailbox", "tempmail_web_api")
class TempMailWebMailbox(BaseMailbox):
    """参考项目同款 Temp-Mail Web API。"""

    @classmethod
    def from_config(cls, config: dict) -> "TempMailWebMailbox":
        return cls(
            base_url=config.get("tempmail_web_base_url", ""),
            proxy=config.get("proxy"),
        )

    def __init__(self, base_url: str = "", proxy: str = None):
        self.base_url = normalize_api_base_url(
            base_url,
            default=DEFAULT_TEMPMAIL_WEB_BASE_URL,
            label="Temp-Mail Web URL",
        )
        self.proxy = str(proxy or "").strip()
        self._executor = None
        self._browser = None
        self._page = None

    def _ensure_browser(self):
        if self._page is not None:
            return self._page
        from camoufox.sync_api import Camoufox

        launch_opts = {"headless": True}
        if self.proxy:
            parsed = urlparse(self.proxy)
            if parsed.scheme and parsed.hostname and parsed.port:
                proxy_config = {"server": f"{parsed.scheme}://{parsed.hostname}:{parsed.port}"}
                if parsed.username:
                    proxy_config["username"] = parsed.username
                if parsed.password:
                    proxy_config["password"] = parsed.password
                launch_opts["proxy"] = proxy_config
            else:
                launch_opts["proxy"] = {"server": self.proxy}
            launch_opts["geoip"] = True
        self._browser = Camoufox(**launch_opts)
        browser = self._browser.__enter__()
        self._page = browser.new_page()
        self._page.goto(self.base_url, wait_until="domcontentloaded", timeout=30000)
        return self._page

    def _run_in_browser_thread(self, fn):
        from concurrent.futures import ThreadPoolExecutor

        if self._executor is None:
            self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="tempmail-web")
        future = self._executor.submit(fn)
        return future.result()

    @staticmethod
    def _decode_json_response(response: dict, action: str):
        import json

        status = int((response or {}).get("status", 0) or 0)
        text = str((response or {}).get("body", "") or "")
        if status != 200:
            raise RuntimeError(
                f"Temp-Mail Web {action} 失败: HTTP {status} {text[:300]}"
            )
        try:
            return json.loads(text)
        except Exception as exc:
            raise RuntimeError(
                f"Temp-Mail Web {action} 返回非 JSON: {exc}; body={text[:300]}"
            ) from exc

    def _request_json(self, method: str, path: str, *, auth_header: str = "") -> dict | list:
        import random
        import time

        target_url = f"{self.base_url.rstrip('/')}/{path.lstrip('/')}"
        action = "创建邮箱" if path.lstrip("/") == "mailbox" else "拉取消息"
        max_attempts = 4 if path.lstrip("/") == "mailbox" else 1

        for attempt in range(1, max_attempts + 1):
            def _browser_call():
                page = self._ensure_browser()
                return page.evaluate(
                    """
                    async ({ targetUrl, method, authHeader, baseUrl }) => {
                      try {
                        const response = await fetch(targetUrl, {
                          method,
                          credentials: 'include',
                          referrer: baseUrl,
                          headers: {
                            'Accept': 'application/json',
                            ...(method === 'GET' ? { 'Cache-Control': 'no-cache' } : {}),
                            ...(authHeader ? { 'Authorization': authHeader } : {}),
                          },
                          ...(method === 'POST' ? { body: '{}' } : {}),
                        });
                        return {
                          status: response.status,
                          body: await response.text(),
                        };
                      } catch (error) {
                        return {
                          status: 0,
                          body: error instanceof Error ? error.message : String(error),
                        };
                      }
                    }
                    """,
                    {
                        "targetUrl": target_url,
                        "method": method,
                        "authHeader": auth_header,
                        "baseUrl": self.base_url,
                    },
                )

            result = self._run_in_browser_thread(_browser_call)
            status = int((result or {}).get("status", 0) or 0)
            if status != 429 or attempt >= max_attempts:
                return self._decode_json_response(result, action)
            wait_seconds = min(20, 3 * attempt + random.uniform(0.5, 2.5))
            print(f"[TempMailWeb] {action} 遇到 429，等待 {wait_seconds:.1f}s 后重试 ({attempt}/{max_attempts})")
            time.sleep(wait_seconds)

        return self._decode_json_response(result, action)

    def acquire_mailbox(self) -> MailboxAccount:
        data = self._request_json("POST", "/mailbox")
        address = str(data.get("address") or data.get("mailbox") or data.get("email") or "").strip()
        token = str(data.get("token") or "").strip()
        if not address or not token:
            raise RuntimeError("Temp-Mail Web 创建邮箱失败")
        print(f"[TempMailWeb] 生成邮箱: {address}")
        return MailboxAccount(email=address, external_id=token)

    def _read_inbox(self, account: MailboxAccount) -> list[dict]:
        if not account.external_id:
            raise RuntimeError("Temp-Mail Web 缺少 token")
        data = self._request_json("GET", "/messages", auth_header=f"Bearer {account.external_id}")
        if isinstance(data, dict):
            if data.get("expired") or data.get("error") or data.get("success") is False:
                raise RuntimeError("Temp-Mail Web 邮箱读取失败")
            data = data.get("messages")
        if not isinstance(data, list):
            raise RuntimeError("Temp-Mail Web 返回无效的邮件列表")
        return data

    @staticmethod
    def _summary(message: dict) -> MailboxMessageSummary:
        date = message.get("createdAt") or message.get("receivedAt")
        try:
            received_at = datetime.fromisoformat(str(date)).isoformat() if date else None
        except ValueError:
            received_at = None
        sender = message.get("from") or message.get("sender") or ""
        if isinstance(sender, dict):
            sender = sender.get("address") or sender.get("email") or ""
        return MailboxMessageSummary(
            id=str(message.get("id") or message.get("_id") or
                   f"{message.get('createdAt', '')}:{message.get('subject', '')}"),
            subject=str(message.get("subject") or ""),
            sender=str(sender),
            received_at=received_at,
            preview=str(message.get("bodyPreview") or message.get("preview") or
                        message.get("text") or message.get("body") or message.get("content") or "")[:240],
        )

    def list_messages(self, account: MailboxAccount, *, limit: int = 20,
                      cursor: str | None = None) -> MailboxMessagePage:
        messages = self._read_inbox(account)
        offset = int(cursor or 0)
        end = offset + limit
        has_more = end < len(messages)
        return MailboxMessagePage(
            [self._summary(message) for message in messages[offset:end]],
            has_more, str(end) if has_more else None,
        )

    def get_message(self, account: MailboxAccount, message_id: str) -> MailboxMessageDetail:
        for message in self._read_inbox(account):
            summary = self._summary(message)
            if summary.id == message_id:
                return MailboxMessageDetail(
                    **vars(summary),
                    to=str(message.get("to") or ""),
                    body_text=str(message.get("text") or message.get("body") or message.get("content") or ""),
                    body_html=str(message.get("html") or ""),
                )
        raise MailboxMessageNotFoundError(message_id)

    def __del__(self):
        executor = getattr(self, "_executor", None)
        browser = getattr(self, "_browser", None)
        if executor is not None and browser is not None:
            try:
                executor.submit(browser.__exit__, None, None, None).result(timeout=5)
            except Exception:
                pass
        if executor is not None:
            try:
                executor.shutdown(wait=False, cancel_futures=False)
            except Exception:
                pass
