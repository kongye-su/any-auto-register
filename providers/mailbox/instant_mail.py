"""InstantMailMailbox email provider."""
import logging
import re

from providers.mailbox.base import BaseMailbox, MailboxAccount
from providers import register_provider

logger = logging.getLogger(__name__)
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
        metadata = ((account.extra or {}).get("provider_resource") or {}).get("metadata") or {}
        saved_service = str(metadata.get("service") or "").strip()
        if saved_service in self.SERVICES:
            saved_api = str(metadata.get("api_url") or "").strip()
            default_api = self.api if saved_service == self.service else self.DEFAULTS[saved_service]["api"]
            return saved_service, saved_api or default_api

        email = str(account.email or "").strip()
        account_id = str(account.account_id or "").strip()
        if "@" in email:
            domain = email.rsplit("@", 1)[1].strip().lower()
            inferred = self._infer_service(domain)
            if inferred == "temp-mail-io" and account_id:
                resolved = "temp-mail"
            else:
                resolved = inferred
        else:
            resolved = self.service

        resolved_api = self.api if resolved == self.service else self.DEFAULTS[resolved]["api"]
        return resolved, resolved_api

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
                      token: str = "", query: dict | None = None, detail: bool = False,
                      service: str | None = None, api: str | None = None):
        import requests
        from urllib.parse import quote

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
        if not response.ok:
            raise RuntimeError(
                f"Instant Mail 请求失败: HTTP {response.status_code} {str(data)[:300]}"
            )
        if target_service in ("HD", "HD_GMAIL") and isinstance(data, dict) and {"data", "type"}.issubset(data):
            data = self._decode_str(data.get("data"), data.get("type"))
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

    def get_email(self) -> MailboxAccount:
        import secrets
        import string

        import time

        import_domain = secrets.choice(self.get_domains())
        name = "".join(secrets.choice(string.ascii_lowercase + string.digits) for _ in range(12))
        if self.service == "temp-mail":
            data = self._request_json("POST", "mailbox")
            email = str(data.get("mailbox") or "").strip() if isinstance(data, dict) else ""
            token = str(data.get("token") or "").strip() if isinstance(data, dict) else ""
        elif self.service == "temp-mail-io":
            data = self._request_json("POST", "v3/email/new", payload={"domain": import_domain, "name": name})
            email = str(data.get("email") or "").strip() if isinstance(data, dict) else ""
            token = ""
        else:
            requested = f"{name}@{import_domain}"
            create_path = "/email" if self.service == "HD" else "/g-mail"
            data = self._request_json("POST", create_path, payload={"email": requested})
            email = str(data.get("email") or "").strip() if isinstance(data, dict) else ""
            token = str((data or {}).get("id") or (data or {}).get("token") or "") if isinstance(data, dict) else ""
        if not email:
            raise RuntimeError(f"Instant Mail 创建邮箱失败: {str(data)[:300]}")
        return MailboxAccount(
            email=email,
            account_id=token,
            extra={
                "provider_resource": {
                    "provider_type": "mailbox",
                    "provider_name": "instant_mail",
                    "resource_type": "mailbox",
                    "resource_identifier": email,
                    "handle": email,
                    "display_name": email,
                    "metadata": {"email": email, "token": token, "service": self.service, "api_url": self.api},
                },
            },
        )

    @staticmethod
    def _message_id(message: dict) -> str:
        return str(message.get("id") or message.get("_id") or message.get("messageId") or "")

    def _fetch_messages(self, account: MailboxAccount) -> list[dict]:
        from urllib.parse import quote

        service, api = self._resolve_account_service(account)
        if service == "temp-mail":
            data = self._request_json("GET", "messages", token=account.account_id, service=service, api=api)
        elif service == "temp-mail-io":
            data = self._request_json(
                "GET", f"v3/email/{quote(account.email, safe='@')}/messages", service=service, api=api,
            )
        else:
            data = self._request_json(
                "GET", f"email/{quote(account.account_id, safe='')}/messages",
                query={"email": account.email}, service=service, api=api,
            )
        items = data if isinstance(data, list) else (data.get("messages", []) if isinstance(data, dict) else [])
        return [self._map_message(item) for item in items if isinstance(item, dict)]

    @staticmethod
    def _map_message(message: dict) -> dict:
        mapped = dict(message)
        message_id = message.get("id") or message.get("_id") or message.get("messageId")
        mapped.update({
            "_id": message_id,
            "messageId": message_id,
            "from": message.get("from") or message.get("fromText") or message.get("sender") or "",
            "bodyPreview": message.get("body_text") or message.get("bodyPreview") or message.get("text") or "",
            "bodyHtml": message.get("body_html") or message.get("bodyHtml") or message.get("html") or "",
            "createdAt": message.get("created_at") or message.get("createdAt"),
            "receivedAt": message.get("created_at") or message.get("receivedAt") or message.get("createdAt"),
            "attachmentsCount": len(message.get("attachments") or [])
            if isinstance(message.get("attachments"), list) else int(message.get("attachmentsCount") or 0),
        })
        return mapped

    def _fetch_detail(self, account: MailboxAccount, message_id: str) -> dict:
        from urllib.parse import quote

        service, api = self._resolve_account_service(account)
        if service == "temp-mail":
            data = self._request_json(
                "GET", f"messages/{quote(message_id, safe='')}", token=account.account_id, service=service, api=api,
            )
        elif service == "temp-mail-io":
            data = self._request_json("GET", f"v3/message/{quote(message_id, safe='')}", service=service, api=api)
        else:
            data = self._request_json(
                "GET", f"email/{quote(account.account_id, safe='')}/messages/{quote(message_id, safe='')}",
                query={"email": account.email}, service=service, api=api,
            )
        return self._map_message(data) if isinstance(data, dict) else {}

    def get_current_ids(self, account: MailboxAccount) -> set:
        try:
            return {self._message_id(item) for item in self._fetch_messages(account) if self._message_id(item)}
        except Exception:
            return set()

    def _iter_new_messages(self, account: MailboxAccount, seen: set[str], keyword: str = ""):
        messages = sorted(
            self._fetch_messages(account),
            key=lambda item: str(item.get("createdAt") or ""), reverse=True,
        )
        for message in messages:
            message_id = self._message_id(message)
            if not message_id or message_id in seen:
                continue
            seen.add(message_id)
            details = self._fetch_detail(account, message_id) or message
            text = " ".join(str(details.get(key) or "") for key in ("subject", "bodyPreview", "bodyHtml"))
            yield message_id, text
