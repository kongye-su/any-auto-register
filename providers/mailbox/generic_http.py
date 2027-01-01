"""通用 HTTP 邮箱驱动 —— 所有步骤通过 DB 配置描述，零代码新增邮箱类型。

步骤管道:
  auth_steps[]  →  create_email  →  list_emails  →  get_detail
   (可选)           (可选)           (必需)          (可选)

配置存储在 provider_definitions.metadata_json 中，
用户填写的值存在 provider_settings.config_json / auth_json 中。
"""
from __future__ import annotations

from copy import deepcopy
from urllib.parse import urlencode

import requests

from providers.mailbox.base import (
    BaseMailbox, MailboxAccount, MailboxMessageDetail, MailboxMessageNotFoundError,
    MailboxMessagePage, MailboxMessageSummary,
)
from providers._tls import mark_session_insecure, suppress_insecure_request_warning
from providers import register_provider


# ---------------------------------------------------------------------------
# 工具函数
# ---------------------------------------------------------------------------

def _deep_get(data, path: str, default=None):
    """简化 dot-path 取值: 'data.list' → data["data"]["list"]"""
    if not path:
        return data
    keys = path.split(".")
    current = data
    for key in keys:
        if isinstance(current, dict):
            current = current.get(key)
        elif isinstance(current, (list, tuple)) and key.isdigit():
            idx = int(key)
            current = current[idx] if 0 <= idx < len(current) else None
        else:
            return default
        if current is None:
            return default
    return current


def _render(template, variables: dict) -> str:
    """替换模板中的 {var} 占位符"""
    if not isinstance(template, str):
        return template
    result = template
    for key, value in variables.items():
        result = result.replace(f"{{{key}}}", str(value or ""))
    return result


def _render_dict(template: dict | None, variables: dict) -> dict:
    """递归替换 dict 中的 {var} 占位符"""
    if not template:
        return {}
    result = {}
    for key, value in template.items():
        if isinstance(value, str):
            result[key] = _render(value, variables)
        elif isinstance(value, dict):
            result[key] = _render_dict(value, variables)
        else:
            result[key] = value
    return result


# ---------------------------------------------------------------------------
# 通用 HTTP 邮箱驱动
# ---------------------------------------------------------------------------

@register_provider("mailbox", "generic_http_mailbox")
class GenericHttpMailbox(BaseMailbox):
    """数据驱动的通用邮箱，所有端点和认证通过配置描述。

    配置来源（按优先级合并）:
      1. pipeline_config: 高级步骤管道（来自 provider_definitions.metadata_json）
      2. settings: 用户 UI 填写的 flat 字段（api_url, list_path, auth_type, …）

    当 pipeline_config 为空时，自动从 settings 的 flat 字段构建管道。
    """

    @classmethod
    def from_config(cls, config: dict) -> "GenericHttpMailbox":
        return cls(
            pipeline_config=config.get("pipeline_config") or {},
            settings=config,
            proxy=config.get("proxy"),
        )

    def __init__(
        self,
        pipeline_config: dict,
        settings: dict,
        proxy: str = None,
    ):
        self._settings = dict(settings or {})
        self._proxy = {"http": proxy, "https": proxy} if proxy else None

        # 从 metadata 管道 + flat settings 合并出最终管道
        self._pipeline = self._build_pipeline(pipeline_config)

        # 运行时变量池：用户配置 + 步骤提取值
        self._vars: dict[str, str] = dict(self._settings)

        # HTTP session（带 cookie jar，支持多步认证）
        self._session: requests.Session | None = None
        self._auth_vars: dict[str, str] | None = None

    def _build_pipeline(self, raw: dict | None) -> dict:
        """从 metadata 管道和 flat settings 合并构建最终管道配置。"""
        pipeline = deepcopy(raw or {})
        s = self._settings

        # flat settings 中的值作为默认，metadata 中的值优先
        pipeline.setdefault("email_mode", s.get("email_mode", "fixed"))
        pipeline.setdefault("response_list_path", s.get("response_list_path", ""))
        pipeline.setdefault("response_id_field", s.get("response_id_field", "id"))

        # 正文字段：逗号分隔字符串 → list
        if "response_body_fields" not in pipeline:
            raw_fields = s.get("response_body_fields", "subject,content,html,text,body,preview")
            pipeline["response_body_fields"] = [f.strip() for f in raw_fields.split(",") if f.strip()]

        # 从 flat settings 构建 list_emails 步骤（如果 metadata 里没有）
        if "list_emails" not in pipeline:
            list_path = s.get("list_path", "")
            if list_path:
                step: dict = {
                    "method": s.get("list_method", "GET"),
                    "path": list_path,
                }
                raw_params = s.get("list_params", "").strip()
                if raw_params:
                    try:
                        import json
                        step["params"] = json.loads(raw_params)
                    except Exception:
                        pass
                pipeline["list_emails"] = step

        # 从 flat settings 构建 create_email 步骤
        if "create_email" not in pipeline:
            create_method = s.get("create_method", "").strip()
            create_path = s.get("create_path", "").strip()
            if create_method and create_path:
                step = {"method": create_method, "path": create_path}
                raw_body = s.get("create_body", "").strip()
                if raw_body:
                    try:
                        import json
                        step["body"] = json.loads(raw_body)
                    except Exception:
                        pass
                email_field = s.get("create_email_field", "").strip()
                if email_field:
                    step["extract"] = {"email": email_field}
                pipeline["create_email"] = step

        # 从 flat settings 构建 get_detail 步骤
        if "get_detail" not in pipeline:
            detail_path = s.get("detail_path", "").strip()
            if detail_path:
                pipeline["get_detail"] = {"method": "GET", "path": detail_path}

        return pipeline

    # ── HTTP session 管理 ──────────────────────────────────────────────

    def _get_session(self) -> requests.Session:
        if self._session is None:
            s = requests.Session()
            s.proxies = self._proxy or {}
            mark_session_insecure(s)
            ua = self._settings.get("user_agent") or (
                "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/145.0.0.0 Safari/537.36"
            )
            s.headers.update({"user-agent": ua})

            # 根据 auth_type 自动注入认证 header
            auth_type = self._settings.get("auth_type", "none")
            token = self._settings.get("auth_token", "")
            if token:
                if auth_type == "bearer":
                    s.headers["authorization"] = f"Bearer {token}"
                elif auth_type == "header":
                    header_name = self._settings.get("auth_header_name", "authorization")
                    s.headers[header_name] = token
                elif auth_type == "api_key_param":
                    # api_key 作为查询参数，在每次请求时注入
                    pass

            self._session = s
        return self._session

    # ── 步骤执行引擎 ──────────────────────────────────────────────────

    def _execute_step(self, step_config: dict) -> dict | list | None:
        """执行单个 HTTP 步骤，返回响应 JSON。"""
        session = self._get_session()
        api_url = self._vars.get("api_url", "").rstrip("/")

        method = _render(step_config.get("method", "GET"), self._vars).upper()
        path = _render(step_config.get("path", ""), self._vars)
        url = f"{api_url}{path}" if not path.startswith("http") else path

        # headers
        headers = _render_dict(step_config.get("headers"), self._vars)

        # query params
        params = _render_dict(step_config.get("params"), self._vars)

        # api_key 作为查询参数注入
        if self._settings.get("auth_type") == "api_key_param" and self._settings.get("auth_token"):
            key_name = self._settings.get("auth_header_name", "apikey")
            params[key_name] = self._settings["auth_token"]

        # body
        content_type = step_config.get("content_type", "json")
        body_template = step_config.get("body")
        body = _render_dict(body_template, self._vars) if body_template else None

        kwargs: dict = {"timeout": int(step_config.get("timeout", 15))}
        if headers:
            kwargs["headers"] = headers
        if params:
            kwargs["params"] = params

        if body and method in ("POST", "PUT", "PATCH"):
            if content_type == "form":
                kwargs["data"] = urlencode(body)
                kwargs.setdefault("headers", {})["content-type"] = "application/x-www-form-urlencoded"
            else:
                kwargs["json"] = body

        with suppress_insecure_request_warning():
            resp = session.request(method, url, **kwargs)

        resp.raise_for_status()
        if not 200 <= resp.status_code < 300:
            raise requests.HTTPError(f"Generic HTTP mailbox: HTTP {resp.status_code}", response=resp)

        try:
            resp_data = resp.json()
        except Exception:
            resp_data = {"_text": resp.text}

        # 提取变量
        extract_map = step_config.get("extract") or {}
        for var_name, json_path in extract_map.items():
            extracted = _deep_get(resp_data, json_path)
            if extracted is not None:
                self._vars[var_name] = str(extracted)

        # 提取 cookie
        cookie_name = step_config.get("extract_cookie")
        if cookie_name:
            for cookie in session.cookies:
                if cookie_name in cookie.name:
                    self._vars["session_token"] = cookie.value
                    break

        return resp_data

    def _reset_vars(self) -> None:
        if self._auth_vars is None:
            self._vars = dict(self._settings)
            for step in self._pipeline.get("auth_steps") or []:
                self._execute_step(step)
            self._auth_vars = dict(self._vars)
        self._vars = dict(self._auth_vars)

    def acquire_mailbox(self) -> MailboxAccount:
        self._reset_vars()
        email_mode = self._pipeline["email_mode"]

        if email_mode == "namespace_tag":
            import random
            import string

            namespace = self._vars.get("namespace", "")
            tag_prefix = self._vars.get("tag_prefix", "")
            suffix = "".join(random.choices(string.ascii_lowercase + string.digits, k=12))
            tag = f"{tag_prefix}.{suffix}" if tag_prefix else suffix
            self._vars.update(email=f"{namespace}.{tag}@inbox.testmail.app", tag=tag)
        elif email_mode == "generate":
            create_step = self._pipeline.get("create_email")
            if not create_step:
                raise RuntimeError("Generic HTTP mailbox requires a create_email step in generate mode")
            self._vars.pop("email", None)
            self._vars.pop("external_id", None)
            for step in create_step if isinstance(create_step, list) else [create_step]:
                self._execute_step(step)

        email = self._vars.get("email", "")
        if not email:
            raise RuntimeError("Generic HTTP mailbox pipeline did not supply an email")
        metadata = {
            key: value for key, value in self._vars.items()
            if key not in self._settings and key not in {"email", "external_id", "session_token"}
            and value != self._auth_vars.get(key)
        }
        return MailboxAccount(
            email=email, external_id=self._vars.get("external_id", ""),
            extra={"metadata": metadata} if metadata else {},
        )

    def _set_account_vars(self, account: MailboxAccount) -> None:
        self._reset_vars()
        self._vars.update({
            key: value for key, value in account.extra.get("metadata", {}).items()
            if key not in self._settings and key != "session_token"
        })
        self._vars.update(email=account.email, external_id=account.external_id)

    def _read_mailbox(self, account: MailboxAccount) -> list[dict]:
        self._set_account_vars(account)
        list_step = self._pipeline.get("list_emails")
        if not list_step:
            raise RuntimeError("Generic HTTP mailbox requires a list_emails step")
        items = _deep_get(self._execute_step(list_step), self._pipeline["response_list_path"])
        if not isinstance(items, list):
            raise RuntimeError("Generic HTTP mailbox pipeline response must contain a message list")
        return items

    def _summary(self, item: dict) -> dict:
        return {
            "id": str(item.get(self._pipeline["response_id_field"]) or ""),
            "subject": item.get("subject") or "",
            "sender": item.get("sender") or item.get("from") or "",
            "received_at": item.get("received_at") or item.get("receivedAt") or item.get("createdAt"),
            "preview": item.get("preview") or "",
        }

    def list_messages(self, account: MailboxAccount, *, limit: int = 20,
                      cursor: str | None = None) -> MailboxMessagePage:
        items = [item for item in self._read_mailbox(account) if item.get(self._pipeline["response_id_field"])]
        start = int(cursor or 0)
        end = start + limit
        has_more = end < len(items)
        return MailboxMessagePage(
            items=[MailboxMessageSummary(**self._summary(item)) for item in items[start:end]],
            has_more=has_more, next_cursor=str(end) if has_more else None,
        )

    def get_message(self, account: MailboxAccount, message_id: str) -> MailboxMessageDetail:
        if not message_id:
            raise MailboxMessageNotFoundError(message_id)
        id_field = self._pipeline["response_id_field"]
        if step := self._pipeline.get("get_detail"):
            self._set_account_vars(account)
            self._vars["message_id"] = message_id
            try:
                item = self._execute_step(step)
            except requests.HTTPError as exc:
                if exc.response is not None and exc.response.status_code == 404:
                    raise MailboxMessageNotFoundError(message_id) from exc
                raise
            if item is None or item == {}:
                raise MailboxMessageNotFoundError(message_id)
            if not isinstance(item, dict):
                raise RuntimeError("Generic HTTP mailbox detail response must contain a message object")
            if id_field in item and str(item[id_field]) != message_id:
                raise MailboxMessageNotFoundError(message_id)
        else:
            item = next((item for item in self._read_mailbox(account)
                         if str(item.get(id_field)) == message_id and item.get(id_field) is not None), None)
            if item is None:
                raise MailboxMessageNotFoundError(message_id)

        summary = self._summary(item)
        summary["id"] = message_id
        body_text = item.get("body_text")
        if body_text is None:
            body_text = "\n".join(
                str(item[field]) for field in self._pipeline["response_body_fields"]
                if field not in {"subject", "html", "body_html", "preview"} and item.get(field)
            )
        code = item.get("verification_code")
        return MailboxMessageDetail(
            **summary, to=item.get("to") or "", body_text=body_text,
            body_html=item.get("body_html") or item.get("html") or "",
            metadata={"verification_code": code} if code is not None else {},
        )
