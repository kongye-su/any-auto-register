"""InstantMailMailbox email provider."""
from datetime import datetime
from urllib.parse import quote

from providers import register_provider
from providers.mailbox.base import (
    BaseMailbox,
    MailboxAccount,
    MailboxMessageDetail,
    MailboxMessageNotFoundError,
    MailboxMessagePage,
    MailboxMessageSummary,
)

DEFAULT_INSTANT_MAIL_API_URL = "https://api.internal.temp-mail.io/api"


@register_provider("mailbox", "instant_mail_api")
class InstantMailMailbox(BaseMailbox):
    """Instant Mail 的四种后端适配器。"""

    SERVICES = {"temp-mail", "HD", "HD_GMAIL", "temp-mail-io"}
    DEFAULTS = {
        "temp-mail": {"api": "https://mob2.temp-mail.org", "domains": "random.com"},
        "temp-mail-io": {"api": DEFAULT_INSTANT_MAIL_API_URL, "domains": ""},
        "HD": {"api": "https://mail-server.1timetech.com/api", "domains": "gmail10p.com,oletters.com,oemails.com,oegmail.com,suiemail.com,voewo.com,yanemail.com"},
        "HD_GMAIL": {"api": "https://mail-server-2.1timetech.com/api", "domains": "gmail.com"},
    }
    ENCRYPT_KEY = "ao-sq" + "-=x-5b-4*-Bz"
    SERVICE_LABELS = {"HD_GMAIL": "HD Gmail", "HD": "HD", "temp-mail": "temp-mail", "temp-mail-io": "temp-mail.io"}

    @classmethod
    def list_domain_options(cls) -> list[dict]:
        import requests

        options = [
            {"value": f"{service}::{domain}", "label": f"{domain}（{cls.SERVICE_LABELS[service]}）"}
            for service, defaults in cls.DEFAULTS.items()
            for domain in defaults["domains"].split(",")
            if domain
        ]
        response = requests.get(
            f"{DEFAULT_INSTANT_MAIL_API_URL}/v4/domains",
            headers={
                "accept": "application/json, text/plain, */*",
                "application-name": "web",
                "application-version": "2.2.29",
                "origin": "https://temp-mail.io",
                "referer": "https://temp-mail.io/",
            },
            timeout=15,
        )
        if not response.ok:
            raise RuntimeError(f"Instant Mail 获取域名失败: HTTP {response.status_code}")
        data = response.json()
        domains = data.get("domains", []) if isinstance(data, dict) else []
        options.extend(
            {"value": f"temp-mail-io::{domain}", "label": f"{domain}（temp-mail.io）"}
            for item in domains or []
            if (domain := str(item.get("name") if isinstance(item, dict) else item).strip())
        )
        return options

    @classmethod
    def from_config(cls, config: dict) -> "InstantMailMailbox":
        return cls(
            domain=config.get("instant_mail_domain", ""),
            app_key=config.get("instant_mail_app_key", ""),
            proxy=config.get("proxy"),
        )

    def __init__(self, domain: str = "", app_key: str = "", proxy: str = None):
        raw_domain = str(domain or "").strip().lstrip("@")
        selected_service, separator, selected_domain = raw_domain.partition("::")
        if separator and selected_service in self.SERVICES:
            service = selected_service
            raw_domain = selected_domain
        else:
            service = self._infer_service(raw_domain)
        if service not in self.SERVICES:
            raise ValueError(f"Instant Mail 不支持的服务: {service}")
        self.service = service
        defaults = self.DEFAULTS[service]
        self.api = defaults["api"]
        self.domain = raw_domain
        self.app_key = str(app_key or "").strip()
        self.domains = defaults["domains"]
        self.proxy = {"http": proxy, "https": proxy} if proxy else None

    @classmethod
    def _infer_service(cls, domain: str) -> str:
        normalized = str(domain or "").strip().lower()
        if normalized == "random.com":
            return "temp-mail"
        if normalized == "gmail.com":
            return "HD_GMAIL"
        if normalized in {
            item.strip().lower()
            for item in cls.DEFAULTS["HD"]["domains"].split(",")
            if item.strip()
        }:
            return "HD"
        return "temp-mail-io"

    def _resolve_account_service(self, account: MailboxAccount) -> tuple[str, str]:
        metadata = account.extra.get("metadata", {})
        saved_service = str(metadata.get("service") or "").strip()
        if saved_service in self.SERVICES:
            saved_api = str(metadata.get("api_url") or "").strip()
            default_api = self.api if saved_service == self.service else self.DEFAULTS[saved_service]["api"]
            return saved_service, saved_api or default_api
        domain = metadata.get("domain") or account.email.rpartition("@")[2]
        if domain:
            inferred = self._infer_service(domain)
            resolved = "temp-mail" if inferred == "temp-mail-io" and account.external_id else inferred
        else:
            resolved = self.service
        return resolved, self.api if resolved == self.service else self.DEFAULTS[resolved]["api"]

    def _headers(self, service: str | None = None) -> dict:
        target = service or self.service
        if target == "temp-mail":
            return {"accept": "application/json", "accept-encoding": "gzip", "user-agent": "3.49"}
        if target in ("HD", "HD_GMAIL"):
            if not self.app_key:
                raise RuntimeError(f"Instant Mail {target} 未配置 App Key")
            return {"accept": "application/json", "x-app-key": self.app_key, "connection": "close"}
        return {
            "authority": "api.internal.temp-mail.io",
            "accept": "application/json, text/plain, */*",
            "accept-language": "en-US,en;q=0.9,vi;q=0.8",
            "application-name": "web",
            "application-version": "2.2.29",
            "origin": "https://temp-mail.io",
            "referer": "https://temp-mail.io/",
            "user-agent": "Mozilla/5.0 (Linux; Android 10) AppleWebKit/537.36 Chrome/118.0.5993.80 Mobile Safari/537.36",
        }

    def _request_json(self, method: str, path: str, *, payload: dict | None = None,
                      token: str = "", query: dict | None = None, message_id: str | None = None,
                      service: str | None = None, api: str | None = None):
        import requests

        target_service = service or self.service
        target_api = api or self.api
        url = f"{target_api}/{path.lstrip('/')}"
        headers = self._headers(target_service)
        body = None
        params = None
        if target_service == "temp-mail":
            headers["authorization"] = token or ""
        elif target_service in ("HD", "HD_GMAIL"):
            plain = query or payload or {}
            encoded = self._encode_str(plain)
            if method.upper() == "GET":
                url += "?" + quote(encoded, safe="")
            else:
                body = encoded.encode("utf-8")
                # urllib in the reference client sends the cipher as a raw form body.
                headers["content-type"] = "application/x-www-form-urlencoded"
        elif query:
            params = query
        if method.upper() == "POST" and target_service not in ("HD", "HD_GMAIL"):
            body = payload
        response = requests.request(
            method, url, json=body if isinstance(body, dict) else None,
            data=body if isinstance(body, (str, bytes)) else None, params=params,
            proxies=self.proxy, timeout=15, headers=headers,
        )
        try:
            data = response.json()
        except ValueError:
            data = response.text
        if isinstance(data, dict) and data.get("code") == 101:
            raise RuntimeError("Instant Mail 邮箱凭据无效 (code 101)")
        if message_id is not None and response.status_code == 404:
            raise MailboxMessageNotFoundError(message_id)
        if not response.ok:
            raise RuntimeError(
                f"Instant Mail 请求失败: HTTP {response.status_code} {str(data)[:300]}"
            )
        if target_service in ("HD", "HD_GMAIL") and isinstance(data, dict) and {"data", "type"}.issubset(data):
            data = self._decode_str(data.get("data"), data.get("type"))
        if isinstance(data, dict):
            if message_id is not None and str(data.get("code")) == "404":
                raise MailboxMessageNotFoundError(message_id)
            if data.get("success") is False or data.get("error"):
                raise RuntimeError("Instant Mail 上游请求失败")
        return data

    @classmethod
    def _replace_chars(cls, text: str) -> str:
        temporary = "__TMP__"
        value = "".join(reversed(list(text or "")))
        for pair in cls.ENCRYPT_KEY.split("-"):
            if len(pair) == 2:
                value = value.replace(pair[0], temporary).replace(pair[1], pair[0]).replace(temporary, pair[1])
        return value

    @classmethod
    def _encode_str(cls, value) -> str:
        import base64
        import json

        raw = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, separators=(",", ":"))
        encoded = base64.b64encode(raw.encode("utf-8")).decode("ascii")
        return cls._replace_chars(encoded)

    @classmethod
    def _decode_str(cls, value, value_type=None):
        import base64
        import json

        if value is None:
            return None
        raw = base64.b64decode(cls._replace_chars(str(value))).decode("utf-8")
        return raw if value_type == "string" else json.loads(raw)

    def get_domains(self) -> list[str]:
        if self.service == "temp-mail":
            domains = ["random.com"]
        elif self.service in ("HD", "HD_GMAIL"):
            domains = [item.strip() for item in self.domains.split(",") if item.strip()]
        else:
            data = self._request_json("GET", "v4/domains")
            values = data.get("domains", []) if isinstance(data, dict) else []
            domains = [
                str(item.get("name") if isinstance(item, dict) else item).strip()
                for item in values or []
            ]
        domains = [value for value in domains if value]
        if self.domain:
            domains = [value for value in domains if value.lower() == self.domain.lower()]
        if not domains:
            raise RuntimeError("Instant Mail 没有可用域名，请检查域名设置")
        return domains

    def acquire_mailbox(self) -> MailboxAccount:
        import secrets
        import string

        domain = secrets.choice(self.get_domains())
        name = "".join(secrets.choice(string.ascii_lowercase + string.digits) for _ in range(12))
        if self.service == "temp-mail":
            data = self._request_json("POST", "mailbox")
            email = str(data.get("mailbox") or "").strip()
            external_id = str(data.get("token") or "").strip()
        elif self.service == "temp-mail-io":
            data = self._request_json("POST", "v3/email/new", payload={"domain": domain, "name": name})
            email = str(data.get("email") or "").strip()
            external_id = ""
        else:
            create_path = "/email" if self.service == "HD" else "/g-mail"
            data = self._request_json("POST", create_path, payload={"email": f"{name}@{domain}"})
            email = str(data.get("email") or "").strip()
            external_id = str(data.get("id") or "").strip()
        if not email or (self.service != "temp-mail-io" and not external_id):
            raise RuntimeError("Instant Mail 创建邮箱失败")
        metadata = {"service": self.service, "domain": email.rpartition("@")[2] or domain}
        if self.api != self.DEFAULTS[self.service]["api"]:
            metadata["api_url"] = self.api
        return MailboxAccount(email=email, external_id=external_id, extra={"metadata": metadata})

    @staticmethod
    def _address(value: str | dict | list) -> str:
        if isinstance(value, list):
            return ", ".join(InstantMailMailbox._address(item) for item in value)
        if isinstance(value, dict):
            return str(value.get("address") or value.get("email") or value.get("name") or "")
        return str(value or "")

    @classmethod
    def _summary(cls, message: dict) -> MailboxMessageSummary:
        date = message.get("created_at") or message.get("receivedAt") or message.get("createdAt")
        try:
            received_at = datetime.fromisoformat(str(date)).isoformat() if date else None
        except ValueError:
            received_at = None
        return MailboxMessageSummary(
            id=str(message.get("id") or message.get("_id") or message.get("messageId") or ""),
            subject=str(message.get("subject") or ""),
            sender=cls._address(message.get("from") or message.get("fromText") or message.get("sender") or ""),
            received_at=received_at,
            preview=str(message.get("bodyPreview") or message.get("preview") or
                        message.get("body_text") or message.get("text") or "")[:240],
        )

    def list_messages(self, account: MailboxAccount, *, limit: int = 20,
                      cursor: str | None = None) -> MailboxMessagePage:
        service, api = self._resolve_account_service(account)
        if service == "temp-mail":
            data = self._request_json("GET", "messages", token=account.external_id, service=service, api=api)
        elif service == "temp-mail-io":
            email = quote(account.email, safe="@")
            data = self._request_json("GET", f"v3/email/{email}/messages", service=service, api=api)
        else:
            mailbox_id = quote(account.external_id, safe="")
            data = self._request_json(
                "GET", f"email/{mailbox_id}/messages", query={"email": account.email}, service=service, api=api,
            )
        messages = data.get("messages") if isinstance(data, dict) else data
        if not isinstance(messages, list):
            raise RuntimeError("Instant Mail 返回无效的邮件列表")
        items = [summary for message in messages if (summary := self._summary(message)).id]
        items.sort(key=lambda item: item.received_at or "", reverse=True)
        offset = int(cursor or 0)
        end = offset + limit
        has_more = end < len(items)
        return MailboxMessagePage(items[offset:end], has_more, str(end) if has_more else None)

    def get_message(self, account: MailboxAccount, message_id: str) -> MailboxMessageDetail:
        service, api = self._resolve_account_service(account)
        encoded_id = quote(message_id, safe="")
        if service == "temp-mail":
            data = self._request_json(
                "GET", f"messages/{encoded_id}", token=account.external_id,
                message_id=message_id, service=service, api=api,
            )
        elif service == "temp-mail-io":
            data = self._request_json("GET", f"v3/message/{encoded_id}", message_id=message_id, service=service, api=api)
        else:
            mailbox_id = quote(account.external_id, safe="")
            data = self._request_json(
                "GET", f"email/{mailbox_id}/messages/{encoded_id}", query={"email": account.email},
                message_id=message_id, service=service, api=api,
            )
        if data is None or data == {} or data == []:
            raise MailboxMessageNotFoundError(message_id)
        if not isinstance(data, dict):
            raise RuntimeError("Instant Mail 返回无效的邮件详情")
        summary = self._summary(data)
        if summary.id and summary.id != message_id:
            raise MailboxMessageNotFoundError(message_id)
        summary.id = message_id
        html = data.get("body_html") or data.get("bodyHtml") or data.get("html") or ""
        return MailboxMessageDetail(
            **vars(summary),
            to=self._address(data.get("to") or ""),
            body_text=str(data.get("body_text") or data.get("bodyText") or data.get("text") or data.get("body") or ""),
            body_html="\n".join(html) if isinstance(html, list) else str(html),
        )
