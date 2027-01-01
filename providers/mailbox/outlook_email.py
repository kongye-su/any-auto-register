"""outlookEmail 对外 API 邮箱 provider。"""
from __future__ import annotations

import re
import threading
import time
from datetime import datetime, timezone
from email.utils import getaddresses, parsedate_to_datetime
from typing import Any
from urllib.parse import quote, urlparse

import requests

from providers._tls import mark_session_insecure, suppress_insecure_request_warning
from providers import register_provider
from providers.mailbox.base import (
    BaseMailbox,
    MailboxAccount,
    MailboxMessageDetail,
    MailboxMessageNotFoundError,
    MailboxMessagePage,
    MailboxMessageSummary,
)


def _text(value: Any) -> str:
    return str(value or "").strip()


def _truthy(value: Any) -> bool:
    return _text(value).lower() in {"1", "true", "yes", "on", "y"}


def _split_names(value: Any) -> list[str]:
    if isinstance(value, (list, tuple, set)):
        raw_items = [str(item or "") for item in value]
    else:
        raw_items = re.split(r"[,，\n\r]+", str(value or ""))
    result: list[str] = []
    seen: set[str] = set()
    for item in raw_items:
        name = item.strip()
        key = name.lower()
        if name and key not in seen:
            seen.add(key)
            result.append(name)
    return result


def _normalize_base_url(value: str) -> str:
    raw = _text(value)
    if not raw:
        raise RuntimeError("outlookEmail 未配置服务地址")
    if "://" not in raw:
        raw = f"https://{raw.lstrip('/')}"
    parsed = urlparse(raw)
    if not parsed.scheme or not parsed.netloc:
        raise ValueError(f"outlookEmail 服务地址无效: {value!r}")
    return raw.rstrip("/")


def _bounded_int(value: Any, *, default: int, minimum: int, maximum: int) -> int:
    try:
        number = int(value)
    except (TypeError, ValueError):
        number = default
    return min(max(number, minimum), maximum)


@register_provider("mailbox", "outlook_email_api")
class OutlookEmailMailbox(BaseMailbox):
    """通过 assast/outlookEmail 对外 API 读取 Outlook/Hotmail 邮件。"""

    def __init__(
        self,
        *,
        api_url: str,
        api_key: str,
        admin_password: str = "",
        fixed_email: str = "",
        group_id: str = "",
        account_limit: str | int = "",
        account_offset: str | int = "",
        account_sort_by: str = "",
        account_sort_order: str = "",
        account_tag_ids: str = "",
        account_include_untagged: str | bool = "",
        use_aliases_only: str | bool = "",
        email_folder: str = "",
        email_top: str | int = "",
        email_subject_contains: str = "",
        email_from_contains: str = "",
        email_keyword: str = "",
        poll_interval: str | int = "",
        skip_tag_names: str | list[str] = "",
        reserve_tag_names: str | list[str] = "",
        register_success_tag_names: str | list[str] = "",
        plus_success_tag_names: str | list[str] = "",
        proxy: str | None = None,
    ):
        self.api = _normalize_base_url(api_url)
        self.api_key = _text(api_key)
        self.admin_password = _text(admin_password)
        self.fixed_email = _text(fixed_email)
        self.group_id = _text(group_id)
        self.account_limit = _bounded_int(account_limit, default=100, minimum=1, maximum=10000)
        self.account_offset = _bounded_int(account_offset, default=0, minimum=0, maximum=1000000)
        self.account_sort_by = _text(account_sort_by)
        self.account_sort_order = _text(account_sort_order).lower()
        self.account_tag_ids = _text(account_tag_ids)
        self.account_include_untagged = _truthy(account_include_untagged)
        self.use_aliases_only = _truthy(use_aliases_only)
        self.email_folder = _text(email_folder).lower() or "all"
        self.email_top = _bounded_int(email_top, default=10, minimum=1, maximum=50)
        self.email_subject_contains = _text(email_subject_contains)
        self.email_from_contains = _text(email_from_contains)
        self.default_keyword = _text(email_keyword)
        self.poll_interval = _bounded_int(poll_interval, default=4, minimum=1, maximum=30)
        self.skip_tag_names = _split_names(skip_tag_names)
        self.reserve_tag_names = _split_names(reserve_tag_names)
        self.register_success_tag_names = _split_names(register_success_tag_names)
        self.plus_success_tag_names = _split_names(plus_success_tag_names)
        self.proxy = {"http": proxy, "https": proxy} if proxy else None
        self._session: requests.Session | None = None
        self._admin_session: requests.Session | None = None
        self._csrf_token: str = ""
        self._alias_queue: list[dict[str, Any]] = []
        self._alias_lock = threading.Lock()

        self._assert_ready()

    @classmethod
    def from_config(cls, config: dict) -> "OutlookEmailMailbox":
        return cls(
            api_url=config.get("outlook_email_api_url", ""),
            api_key=config.get("outlook_email_api_key", ""),
            admin_password=config.get("outlook_email_admin_password", ""),
            fixed_email=config.get("outlook_email_fixed_email", ""),
            group_id=config.get("outlook_email_group_id", ""),
            account_limit=config.get("outlook_email_account_limit", ""),
            account_offset=config.get("outlook_email_account_offset", ""),
            account_sort_by=config.get("outlook_email_account_sort_by", ""),
            account_sort_order=config.get("outlook_email_account_sort_order", ""),
            account_tag_ids=config.get("outlook_email_account_tag_ids", ""),
            account_include_untagged=config.get("outlook_email_account_include_untagged", ""),
            use_aliases_only=config.get("outlook_email_use_aliases_only", ""),
            email_folder=config.get("outlook_email_folder", ""),
            email_top=config.get("outlook_email_top", ""),
            email_subject_contains=config.get("outlook_email_subject_contains", ""),
            email_from_contains=config.get("outlook_email_from_contains", ""),
            email_keyword=config.get("outlook_email_keyword", ""),
            poll_interval=config.get("outlook_email_poll_interval", ""),
            skip_tag_names=config.get("outlook_email_skip_tag_names", ""),
            reserve_tag_names=config.get("outlook_email_reserve_tag_names", ""),
            register_success_tag_names=config.get("outlook_email_register_success_tag_names", ""),
            plus_success_tag_names=config.get("outlook_email_plus_success_tag_names", ""),
            proxy=config.get("proxy") or config.get("mailbox_proxy"),
        )

    def _assert_ready(self) -> None:
        if not self.api_key:
            raise RuntimeError("outlookEmail 未配置 API Key")

    def _get_session(self) -> requests.Session:
        if self._session is None:
            session = requests.Session()
            session.proxies = self.proxy or {}
            mark_session_insecure(session)
            session.headers.update(
                {
                    "X-API-Key": self.api_key,
                    "user-agent": "aBaiAutoplus/outlookEmail-mailbox",
                    "accept": "application/json",
                }
            )
            self._session = session
        return self._session

    def _get_json(self, path: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        session = self._get_session()
        clean_params = {
            key: value
            for key, value in (params or {}).items()
            if value not in (None, "")
        }
        url = f"{self.api}{path}"
        with suppress_insecure_request_warning():
            response = session.get(url, params=clean_params, timeout=15)

        try:
            payload = response.json()
        except Exception as exc:
            raise RuntimeError(f"outlookEmail 响应不是 JSON: HTTP {response.status_code}") from exc

        if response.status_code in {401, 403}:
            raise RuntimeError("outlookEmail API Key 认证失败")
        if response.status_code >= 400:
            message = payload.get("error") or payload.get("message") if isinstance(payload, dict) else None
            message = message or f"HTTP {response.status_code}"
            raise RuntimeError(f"outlookEmail 请求失败: {message}")
        if isinstance(payload, dict) and payload.get("success") is False:
            message = payload.get("error") or payload.get("message") or "success=false"
            raise RuntimeError(f"outlookEmail 请求失败: {message}")
        return payload if isinstance(payload, dict) else {"items": payload}

    def _get_admin_session(self) -> requests.Session:
        if self._admin_session is not None:
            return self._admin_session
        if not self.admin_password:
            raise RuntimeError("outlookEmail 未配置管理员密码，无法执行打标签")

        session = requests.Session()
        session.proxies = self.proxy or {}
        mark_session_insecure(session)
        session.headers.update(
            {
                "user-agent": "aBaiAutoplus/outlookEmail-mailbox",
                "accept": "application/json",
            }
        )
        with suppress_insecure_request_warning():
            login_response = session.post(
                f"{self.api}/login",
                json={"password": self.admin_password},
                timeout=15,
            )
        login_payload = self._response_json(login_response, "outlookEmail 登录")
        if login_response.status_code >= 400 or login_payload.get("success") is False:
            message = login_payload.get("error") or login_payload.get("message") or f"HTTP {login_response.status_code}"
            raise RuntimeError(f"outlookEmail 管理端登录失败: {message}")

        with suppress_insecure_request_warning():
            csrf_response = session.get(f"{self.api}/api/csrf-token", timeout=15)
        csrf_payload = self._response_json(csrf_response, "outlookEmail CSRF")
        self._csrf_token = _text(csrf_payload.get("csrf_token"))
        if self._csrf_token:
            session.headers.update({"X-CSRFToken": self._csrf_token})
        self._admin_session = session
        return session

    @staticmethod
    def _response_json(response, label: str) -> dict[str, Any]:
        try:
            payload = response.json()
        except Exception as exc:
            raise RuntimeError(f"{label} 响应不是 JSON: HTTP {response.status_code}") from exc
        return payload if isinstance(payload, dict) else {"items": payload}

    def _admin_get_json(self, path: str, *, params: dict | None = None,
                        missing_message_id: str | None = None) -> dict[str, Any]:
        session = self._get_admin_session()
        with suppress_insecure_request_warning():
            response = session.get(f"{self.api}{path}", params=params, timeout=15)
        if response.status_code == 404 and missing_message_id is not None:
            raise MailboxMessageNotFoundError(missing_message_id)
        payload = self._response_json(response, f"outlookEmail GET {path}")
        if response.status_code >= 400 or payload.get("success") is False:
            message = payload.get("error") or payload.get("message") or f"HTTP {response.status_code}"
            raise RuntimeError(f"outlookEmail 管理端请求失败: {message}")
        return payload

    def _admin_post_json(self, path: str, body: dict[str, Any]) -> dict[str, Any]:
        session = self._get_admin_session()
        with suppress_insecure_request_warning():
            response = session.post(f"{self.api}{path}", json=body, timeout=15)
        payload = self._response_json(response, f"outlookEmail POST {path}")
        if response.status_code >= 400 or payload.get("success") is False:
            message = payload.get("error") or payload.get("message") or f"HTTP {response.status_code}"
            raise RuntimeError(f"outlookEmail 管理端请求失败: {message}")
        return payload

    def _account_query_params(self) -> dict[str, Any]:
        params: dict[str, Any] = {
            "limit": self.account_limit,
            "offset": self.account_offset,
        }
        if self.group_id:
            params["group_id"] = self.group_id
        if self.account_sort_by:
            params["sort_by"] = self.account_sort_by
        if self.account_sort_order in {"asc", "desc"}:
            params["sort_order"] = self.account_sort_order
        if self.account_tag_ids:
            params["tag_ids"] = self.account_tag_ids
            params["include_untagged"] = "true" if self.account_include_untagged else "false"
        return params

    def _email_query_params(self, account: MailboxAccount) -> dict[str, Any]:
        params: dict[str, Any] = {
            "email": account.email,
            "folder": self.email_folder,
            "top": self.email_top,
        }
        if self.email_subject_contains:
            params["subject_contains"] = self.email_subject_contains
        if self.email_from_contains:
            params["from_contains"] = self.email_from_contains
        return params

    def _list_accounts(self) -> list[dict[str, Any]]:
        payload = self._get_json("/api/external/accounts", self._account_query_params())
        items = payload.get("accounts")
        if not isinstance(items, list):
            items = payload.get("items") if isinstance(payload.get("items"), list) else []
        return [item for item in items if isinstance(item, dict)]

    @staticmethod
    def _account_email(item: dict[str, Any]) -> str:
        return _text(item.get("email") or item.get("address") or item.get("mail"))

    @staticmethod
    def _account_aliases(item: dict[str, Any]) -> list[str]:
        try:
            alias_count = int(item.get("alias_count") or 0)
        except (TypeError, ValueError):
            alias_count = 0
        if alias_count <= 0:
            return []

        aliases = item.get("aliases")
        if not isinstance(aliases, list):
            return []

        result: list[str] = []
        seen: set[str] = set()
        for alias in aliases:
            if isinstance(alias, dict):
                email = _text(alias.get("email") or alias.get("address") or alias.get("mail"))
            else:
                email = _text(alias)
            key = email.lower()
            if email and key not in seen:
                seen.add(key)
                result.append(email)
        return result

    @staticmethod
    def _tag_names(item: dict[str, Any]) -> set[str]:
        tags = item.get("tags") if isinstance(item.get("tags"), list) else []
        result = set()
        for tag in tags:
            if isinstance(tag, dict):
                name = _text(tag.get("name"))
            else:
                name = _text(tag)
            if name:
                result.add(name.lower())
        return result

    def _has_skip_tag(self, item: dict[str, Any]) -> bool:
        excluded_tag_names = list(self.skip_tag_names) + list(self.reserve_tag_names)
        if not excluded_tag_names:
            return False
        account_tags = self._tag_names(item)
        return any(name.lower() in account_tags for name in excluded_tag_names)

    def _is_usable_account(self, item: dict[str, Any]) -> bool:
        if self.use_aliases_only:
            if not self._account_aliases(item):
                return False
        elif not OutlookEmailMailbox._account_email(item):
            return False
        if self._has_skip_tag(item):
            return False
        status = _text(item.get("status")).lower()
        refresh_status = _text(item.get("last_refresh_status")).lower()
        disabled_statuses = {"disabled", "deleted", "inactive", "failed", "error", "invalid"}
        if status in disabled_statuses or refresh_status in disabled_statuses:
            return False
        return True

    def _select_account(self) -> dict[str, Any]:
        accounts = self._list_accounts()
        usable = [item for item in accounts if self._is_usable_account(item)]
        if not usable:
            fallback = [item for item in accounts if self._account_email(item) and not self._has_skip_tag(item)]
            usable = fallback
        if not usable:
            raise RuntimeError("outlookEmail 账号列表中没有可用邮箱")
        return usable[0]

    def _expand_alias_candidates(self, accounts: list[dict[str, Any]], *, fallback: bool = False) -> list[dict[str, Any]]:
        candidates: list[dict[str, Any]] = []
        for item in accounts:
            if fallback:
                if self._has_skip_tag(item):
                    continue
                aliases = self._account_aliases(item)
                if not aliases:
                    continue
            else:
                if not self._is_usable_account(item):
                    continue
                aliases = self._account_aliases(item)

            for alias in aliases:
                candidate = dict(item)
                candidate["_selected_alias"] = alias
                candidates.append(candidate)
        return candidates

    def _refill_alias_queue(self) -> None:
        accounts = self._list_accounts()
        candidates = self._expand_alias_candidates(accounts)
        if not candidates:
            candidates = self._expand_alias_candidates(accounts, fallback=True)
        if not candidates:
            raise RuntimeError("outlookEmail 账号列表中没有可用别名邮箱")
        self._alias_queue = candidates

    def _select_alias_account(self) -> dict[str, Any]:
        with self._alias_lock:
            if not self._alias_queue:
                self._refill_alias_queue()
            return self._alias_queue.pop(0)

    def acquire_mailbox(self) -> MailboxAccount:
        if self.fixed_email:
            self._assert_fixed_email_not_skipped()
            account = MailboxAccount(email=self.fixed_email)
        elif self.use_aliases_only:
            item = self._select_alias_account()
            email = _text(item.get("_selected_alias"))
            account = MailboxAccount(
                email=email,
                external_id=_text(item.get("id")),
                extra={"metadata": {"alias_email": email, "source_email": self._account_email(item)}},
            )
        else:
            item = self._select_account()
            account = MailboxAccount(email=self._account_email(item), external_id=_text(item.get("id")))
        self.mark_reserved(account)
        return account

    def _assert_fixed_email_not_skipped(self) -> None:
        if not self.skip_tag_names:
            return
        target = self.fixed_email.lower()
        for item in self._list_accounts():
            if self._account_email(item).lower() == target and self._has_skip_tag(item):
                raise RuntimeError(f"outlookEmail 固定邮箱带有跳过标签，已跳过: {self.fixed_email}")

    @staticmethod
    def _message_id(mail: dict[str, Any]) -> str:
        explicit = _text(mail.get("id") or mail.get("message_id") or mail.get("internet_message_id"))
        if explicit:
            return explicit
        return "|".join(
            _text(mail.get(key))
            for key in ("folder", "date", "from", "subject", "body_preview")
            if _text(mail.get(key))
        )

    @staticmethod
    def _summary(mail: dict[str, Any]) -> MailboxMessageSummary:
        date = mail.get("date") or mail.get("received_at") or mail.get("timestamp")
        try:
            if isinstance(date, (float, int)):
                received_at = datetime.fromtimestamp(date, timezone.utc).isoformat()
            else:
                received_at = datetime.fromisoformat(str(date)).isoformat()
        except (ValueError, OverflowError, OSError):
            try:
                received_at = parsedate_to_datetime(str(date)).isoformat()
            except (TypeError, ValueError, OverflowError):
                received_at = None
        return MailboxMessageSummary(
            id=OutlookEmailMailbox._message_id(mail),
            subject=_text(mail.get("subject")),
            sender=_text(mail.get("from") or mail.get("sender")),
            received_at=received_at,
            preview=_text(mail.get("body_preview") or mail.get("preview") or mail.get("summary")),
        )

    @staticmethod
    def _recipient_matches(mail: dict[str, Any], email: str) -> bool:
        return any(address.casefold() == email.casefold()
                   for _, address in getaddresses([_text(mail.get("to"))]))

    def _list_emails(self, account: MailboxAccount) -> tuple[list[dict[str, Any]], str, bool]:
        payload = self._get_json("/api/external/emails", self._email_query_params(account))
        items = payload.get("emails")
        if not isinstance(items, list):
            items = payload.get("items")
        if not isinstance(items, list):
            raise RuntimeError("outlookEmail 读取邮件失败：无效的邮件列表响应")
        resolved = _text(payload.get("resolved_email"))
        alias = _text(account.extra.get("metadata", {}).get("alias_email"))
        if not alias and (payload.get("matched_alias") or (resolved and resolved.casefold() != account.email.casefold())):
            alias = account.email
        mails = [item for item in items if isinstance(item, dict) and self._message_id(item)
                 and (not alias or self._recipient_matches(item, alias))]
        complete = not (payload.get("has_more") or payload.get("partial") or len(items) >= self.email_top)
        return mails, alias, complete, bool(payload.get("has_more") or len(items) >= self.email_top)

    def list_messages(self, account: MailboxAccount, *, limit: int = 20,
                      cursor: str | None = None) -> MailboxMessagePage:
        start = max(0, int(cursor or 0))
        mails, _, complete, upstream_has_more = self._list_emails(account)
        end = start + limit
        has_more = end < len(mails) or upstream_has_more
        return MailboxMessagePage(
            items=[self._summary(mail) for mail in mails[start:end]],
            has_more=has_more,
            next_cursor=str(end) if has_more else None,
            is_complete=complete,
        )

    def get_message(self, account: MailboxAccount, message_id: str) -> MailboxMessageDetail:
        mails, alias, _, _ = self._list_emails(account)
        for mail in mails:
            if self._message_id(mail) != message_id:
                continue
            if self.admin_password and not any(key in mail for key in ("body", "text", "html", "content")):
                email_path = quote(account.email, safe="")
                id_path = quote(message_id, safe="")
                folder = mail.get("folder") or ("inbox" if self.email_folder == "all" else self.email_folder)
                params = {"folder": folder}
                if mail.get("id_mode"):
                    params["id_mode"] = mail["id_mode"]
                payload = self._admin_get_json(f"/api/email/{email_path}/{id_path}", params=params,
                                               missing_message_id=message_id)
                detail = payload.get("email")
                if not isinstance(detail, dict) or self._message_id(detail) != message_id:
                    raise RuntimeError("outlookEmail 读取邮件失败：无效的邮件详情响应")
                mail = {**mail, **detail}
                if alias and not self._recipient_matches(mail, alias):
                    break
            elif not any(key in mail for key in ("body", "text", "html", "content")):
                raise RuntimeError("outlookEmail 读取正文失败：上游列表未提供正文，且未配置管理员密码")
            body = str(mail.get("body") or mail.get("content") or "")
            is_html = _text(mail.get("body_type")).lower() == "html"
            return MailboxMessageDetail(
                **vars(self._summary(mail)),
                to=_text(mail.get("to")),
                body_text=str(mail.get("text") or ("" if is_html else body)),
                body_html=str(mail.get("html") or (body if is_html else "")),
            )
        raise MailboxMessageNotFoundError(message_id)

    def _list_tags(self) -> list[dict[str, Any]]:
        payload = self._admin_get_json("/api/tags")
        tags = payload.get("tags")
        return [item for item in tags if isinstance(item, dict)] if isinstance(tags, list) else []

    def _get_or_create_tag_id(self, name: str) -> int:
        normalized = name.strip().lower()
        for tag in self._list_tags():
            if _text(tag.get("name")).lower() == normalized:
                return int(tag.get("id") or 0)
        payload = self._admin_post_json("/api/tags", {"name": name, "color": "#1a1a1a"})
        tag = payload.get("tag") if isinstance(payload.get("tag"), dict) else {}
        tag_id = int(tag.get("id") or 0)
        if tag_id <= 0:
            raise RuntimeError(f"outlookEmail 创建标签后未返回有效 ID: {name}")
        return tag_id

    def _resolve_outlook_account_id(self, *, email: str, external_id: str = "") -> int:
        try:
            numeric_id = int(external_id)
        except (TypeError, ValueError):
            numeric_id = 0
        if numeric_id > 0:
            return numeric_id

        target = email.strip().casefold()
        for item in self._list_accounts():
            if self._account_email(item).casefold() == target or any(
                alias.casefold() == target for alias in self._account_aliases(item)
            ):
                try:
                    return int(item.get("id") or 0)
                except (TypeError, ValueError):
                    return 0
        return 0

    def add_tags_to_account(self, *, email: str, external_id: str = "", tag_names: list[str] | None = None) -> list[str]:
        names = _split_names(tag_names or [])
        if not names:
            return []
        resolved_account_id = self._resolve_outlook_account_id(email=email, external_id=external_id)
        if resolved_account_id <= 0:
            raise RuntimeError(f"outlookEmail 未找到可打标签的账号 ID: {email}")

        applied: list[str] = []
        for name in names:
            tag_id = self._get_or_create_tag_id(name)
            if tag_id <= 0:
                continue
            self._admin_post_json(
                "/api/accounts/tags",
                {"account_ids": [resolved_account_id], "tag_id": tag_id, "action": "add"},
            )
            applied.append(name)
        return applied

    def mark_registration_success(self, account: MailboxAccount) -> list[str]:
        return self.add_tags_to_account(
            email=account.email,
            external_id=account.external_id,
            tag_names=self.register_success_tag_names,
        )

    def mark_reserved(self, account: MailboxAccount) -> list[str]:
        return self.add_tags_to_account(
            email=account.email,
            external_id=account.external_id,
            tag_names=self.reserve_tag_names,
        )

    def mark_plus_success(self, account: MailboxAccount) -> list[str]:
        return self.add_tags_to_account(
            email=account.email,
            external_id=account.external_id,
            tag_names=self.plus_success_tag_names,
        )

    def on_registration_event(self, account: MailboxAccount, event: str) -> list[str]:
        if event == "registration_success":
            return self.mark_registration_success(account)
        if event == "plus_success":
            return self.mark_plus_success(account)
        return []
