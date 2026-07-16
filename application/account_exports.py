from __future__ import annotations

import base64
import csv
import io
import json
import zipfile
from dataclasses import dataclass
from datetime import datetime, timezone
from types import SimpleNamespace

from core.datetime_utils import ensure_utc_datetime, serialize_datetime
from domain.accounts import AccountExportSelection, AccountRecord
from infrastructure.account_oauth_repository import AccountOAuthRepository
from infrastructure.accounts_repository import AccountsRepository


CHATGPT_PLATFORM = "chatgpt"
GROK_PLATFORM = "grok"
DEFAULT_CHATGPT_CLIENT_ID = "app_EMoamEEZ73f0CkXaXp7hrann"


@dataclass(slots=True)
class ExportArtifact:
    filename: str
    media_type: str
    content: str | bytes | io.BytesIO


def _decode_jwt_payload(token: str) -> dict:
    try:
        parts = token.split(".")
        if len(parts) < 2:
            return {}
        payload = parts[1]
        padding = 4 - len(payload) % 4
        if padding != 4:
            payload += "=" * padding
        decoded = base64.urlsafe_b64decode(payload)
        return json.loads(decoded)
    except Exception:
        return {}


def _isoformat(value: datetime | None) -> str | None:
    return serialize_datetime(value)


def _timestamp_name(prefix: str, suffix: str) -> str:
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    return f"{prefix}_{timestamp}.{suffix}"


def _credential_value(item: AccountRecord, *keys: str) -> str:
    for key in keys:
        for credential in item.credentials or []:
            if credential.get("scope") == "platform" and credential.get("key") == key and credential.get("value"):
                return str(credential["value"])
    return ""


def _mailbox_provider_name(item: AccountRecord) -> str:
    for resource in item.provider_resources or []:
        if resource.get("resource_type") == "mailbox" and resource.get("provider_name"):
            return str(resource["provider_name"])
    for provider_account in item.provider_accounts or []:
        if provider_account.get("provider_type") == "mailbox" and provider_account.get("provider_name"):
            return str(provider_account["provider_name"])
    return ""


def _chatgpt_auth_info(*tokens: str) -> dict:
    merged: dict = {}
    for token in tokens:
        if not token:
            continue
        payload = _decode_jwt_payload(token)
        auth_info = payload.get("https://api.openai.com/auth", {})
        if isinstance(auth_info, dict):
            for key, value in auth_info.items():
                if value not in (None, "", [], {}):
                    merged[key] = value
    return merged


def _chatgpt_export_payload(item: AccountRecord) -> dict:
    access_token = _credential_value(item, "access_token", "accessToken", "legacy_token")
    refresh_token = _credential_value(item, "refresh_token", "refreshToken")
    id_token = _credential_value(item, "id_token", "idToken")
    session_token = _credential_value(item, "session_token", "sessionToken")
    workspace_id = _credential_value(item, "workspace_id", "workspaceId")
    payload = _decode_jwt_payload(access_token) if access_token else {}
    auth_info = _chatgpt_auth_info(access_token, id_token)
    client_id = _credential_value(item, "client_id", "clientId") or str(payload.get("client_id", "") or DEFAULT_CHATGPT_CLIENT_ID)
    cookies = _credential_value(item, "cookies", "cookie")
    account_id = item.user_id or _credential_value(item, "account_id", "chatgpt_account_id") or ""
    email_service = _mailbox_provider_name(item)

    if not account_id:
        account_id = str(auth_info.get("chatgpt_account_id", "") or auth_info.get("account_id", "") or "")
    if not workspace_id:
        workspace_id = str(auth_info.get("organization_id", "") or "")
    expires_at = None
    exp_timestamp = payload.get("exp")
    if isinstance(exp_timestamp, int) and exp_timestamp > 0:
        expires_at = datetime.fromtimestamp(exp_timestamp, tz=timezone.utc)
    last_refresh_at = item.updated_at
    iat_timestamp = payload.get("iat")
    if isinstance(iat_timestamp, int) and iat_timestamp > 0:
        last_refresh_at = datetime.fromtimestamp(iat_timestamp, tz=timezone.utc)

    return {
        "id": item.id,
        "email": item.email,
        "password": item.password,
        "client_id": client_id,
        "account_id": account_id,
        "workspace_id": workspace_id,
        "access_token": access_token,
        "refresh_token": refresh_token,
        "id_token": id_token,
        "session_token": session_token,
        "cookies": cookies,
        "email_service": email_service,
        "registered_at": _isoformat(item.created_at),
        "last_refresh": _isoformat(last_refresh_at),
        "expires_at": _isoformat(expires_at),
        "lifecycle_status": item.lifecycle_status,
        "validity_status": item.validity_status,
        "plan": item.plan,
        "expires_at_unix": int(expires_at.timestamp()) if expires_at else 0,
    }


def _to_cpa_account(item: AccountRecord) -> SimpleNamespace:
    payload = _chatgpt_export_payload(item)
    return SimpleNamespace(
        email=payload["email"],
        access_token=payload["access_token"],
        refresh_token=payload["refresh_token"],
        id_token=payload["id_token"],
        session_token=payload["session_token"],
        account_id=payload["account_id"],
        user_id=payload["account_id"],
        expired=payload["expires_at"],
        last_refresh=payload["last_refresh"],
        client_id=payload["client_id"],
        cookies=payload["cookies"],
        credentials={
            "access_token": payload["access_token"],
            "refresh_token": payload["refresh_token"],
            "id_token": payload["id_token"],
            "session_token": payload["session_token"],
            "account_id": payload["account_id"],
            "chatgpt_account_id": payload["account_id"],
            "client_id": payload["client_id"],
            "cookies": payload["cookies"],
        },
    )


def _generate_cpa_token_json(item: AccountRecord) -> dict:
    from platforms.chatgpt.cpa_upload import generate_token_json

    return generate_token_json(_to_cpa_account(item))


def _make_sub2api_json(item: AccountRecord) -> dict:
    payload = _chatgpt_export_payload(item)
    return {
        "proxies": [],
        "accounts": [
            {
                "name": payload["email"],
                "platform": "openai",
                "type": "oauth",
                "credentials": {
                    "access_token": payload["access_token"],
                    "chatgpt_account_id": payload["account_id"],
                    "chatgpt_user_id": "",
                    "client_id": payload["client_id"],
                    "expires_at": payload["expires_at_unix"],
                    "expires_in": 863999,
                    "model_mapping": {
                        "gpt-5.1": "gpt-5.1",
                        "gpt-5.1-codex": "gpt-5.1-codex",
                        "gpt-5.1-codex-max": "gpt-5.1-codex-max",
                        "gpt-5.1-codex-mini": "gpt-5.1-codex-mini",
                        "gpt-5.2": "gpt-5.2",
                        "gpt-5.2-codex": "gpt-5.2-codex",
                    },
                    "organization_id": payload["workspace_id"],
                    "refresh_token": payload["refresh_token"],
                },
                "extra": {},
                "concurrency": 10,
                "priority": 1,
                "rate_multiplier": 1,
                "auto_pause_on_expired": True,
            }
        ],
    }


def _make_kiro_go_account(item: AccountRecord) -> dict:
    """Convert a Kiro AccountRecord to Kiro-Go Account JSON format."""
    import uuid
    import time

    access_token = _credential_value(item, "accessToken", "access_token", "legacy_token")
    refresh_token = _credential_value(item, "refreshToken", "refresh_token")
    client_id = _credential_value(item, "clientId", "client_id")
    client_secret = _credential_value(item, "clientSecret", "client_secret")
    session_token = _credential_value(item, "sessionToken", "session_token")
    oauth_provider = _credential_value(item, "oauthProvider")

    # Determine auth method
    auth_method = "idc"
    provider = "BuilderId"
    if oauth_provider:
        lp = oauth_provider.lower()
        if lp in ("google", "github"):
            auth_method = "social"
            provider = "Google" if lp == "google" else "GitHub"

    return {
        "id": str(uuid.uuid4()),
        "email": item.email,
        "nickname": item.email.split("@")[0] if item.email else "",
        "accessToken": access_token,
        "refreshToken": refresh_token,
        "clientId": client_id,
        "clientSecret": client_secret,
        "authMethod": auth_method,
        "provider": provider,
        "region": "us-east-1",
        "startUrl": "https://view.awsapps.com/start" if auth_method == "idc" else "",
        "expiresAt": int(time.time()) + 3600,
        "machineId": str(uuid.uuid4()),
        "weight": 0,
        "enabled": True,
    }


def _make_any2api_kiro_account(item: AccountRecord) -> dict:
    """Convert a Kiro AccountRecord to Any2API KiroAccount format."""
    import uuid

    access_token = _credential_value(item, "accessToken", "access_token", "legacy_token")
    return {
        "id": str(uuid.uuid4()),
        "name": item.email or f"Kiro Account",
        "accessToken": access_token,
        "machineId": str(uuid.uuid4()),
        "preferredEndpoint": "",
        "active": True,
        "updatedAt": _isoformat(item.updated_at) or _isoformat(item.created_at) or "",
    }


def _make_any2api_grok_token(item: AccountRecord) -> dict:
    """Convert a Grok AccountRecord to Any2API GrokToken format."""
    import uuid

    sso = _credential_value(item, "sso")
    sso_rw = _credential_value(item, "sso_rw")
    cookie_token = sso or sso_rw
    return {
        "id": str(uuid.uuid4()),
        "name": item.email or "Grok Token",
        "cookieToken": cookie_token,
        "active": True,
        "updatedAt": _isoformat(item.updated_at) or _isoformat(item.created_at) or "",
    }


def _json_ready(value):
    if isinstance(value, datetime):
        return _isoformat(value)
    return value


def _grok_export_payload(item: AccountRecord, oauth_credentials: list | None = None) -> dict:
    """Export one Grok account as a 6-table full backup object.

    Shape matches the tables:
    accounts / account_overviews / account_credentials / account_oauth_credentials /
    provider_accounts / provider_resources
    """
    overview = dict(item.overview or {})
    checked_at = overview.get("checked_at")
    return {
        "accounts": {
            "id": item.id,
            "platform": item.platform,
            "email": item.email,
            "password": item.password,
            "user_id": item.user_id,
            "created_at": _isoformat(item.created_at),
            "updated_at": _isoformat(item.updated_at),
        },
        "account_overviews": {
            "account_id": item.id,
            "lifecycle_status": item.lifecycle_status,
            "validity_status": item.validity_status,
            "plan": item.plan,
            "remote_email": str(overview.get("remote_email") or ""),
            "checked_at": _json_ready(checked_at),
            "summary_json": overview,
        },
        "account_credentials": [
            {
                "id": credential.get("id"),
                "account_id": item.id,
                "scope": credential.get("scope") or "platform",
                "provider_name": credential.get("provider_name") or item.platform,
                "credential_type": credential.get("credential_type") or "",
                "key": credential.get("key") or "",
                "value": credential.get("value") or "",
                "is_primary": bool(credential.get("is_primary")),
                "source": credential.get("source") or "",
                "metadata_json": dict(credential.get("metadata") or {}),
            }
            for credential in (item.credentials or [])
            if str(credential.get("key") or "").strip()
        ],
        "account_oauth_credentials": [
            {
                "id": credential.id,
                "account_id": item.id,
                "platform": credential.platform,
                "access_token": credential.access_token,
                "refresh_token": credential.refresh_token,
                "expires_at": _isoformat(credential.expires_at),
                "last_refresh_at": _isoformat(credential.last_refresh_at),
                "created_at": _isoformat(credential.created_at),
                "updated_at": _isoformat(credential.updated_at),
            }
            for credential in (oauth_credentials or [])
        ],
        "provider_accounts": [
            {
                "id": provider_account.get("id"),
                "account_id": item.id,
                "provider_type": provider_account.get("provider_type") or "",
                "provider_name": provider_account.get("provider_name") or "",
                "login_identifier": provider_account.get("login_identifier") or "",
                "display_name": provider_account.get("display_name") or "",
                "credentials_json": dict(provider_account.get("credentials") or {}),
                "metadata_json": dict(provider_account.get("metadata") or {}),
            }
            for provider_account in (item.provider_accounts or [])
        ],
        "provider_resources": [
            {
                "id": provider_resource.get("id"),
                "account_id": item.id,
                "provider_type": provider_resource.get("provider_type") or "",
                "provider_name": provider_resource.get("provider_name") or "",
                "resource_type": provider_resource.get("resource_type") or "",
                "resource_identifier": provider_resource.get("resource_identifier") or "",
                "handle": provider_resource.get("handle") or "",
                "display_name": provider_resource.get("display_name") or "",
                "metadata_json": dict(provider_resource.get("metadata") or {}),
            }
            for provider_resource in (item.provider_resources or [])
        ],
    }


def _format_grok_cpa_timestamp(value: datetime | str | None) -> str:
    normalized = ensure_utc_datetime(value)
    if normalized is None:
        return ""
    return normalized.replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _safe_filename_part(value: str) -> str:
    return "".join(
        character if character.isalnum() or character in "._@+-" else "_"
        for character in str(value or "").strip()
    )


def _grok_cpa_payload(item: AccountRecord, oauth_credential) -> dict:
    from platforms.grok.protocol_mailbox import (
        GROK_OAUTH_BASE_URL,
        GROK_OAUTH_REDIRECT_URI,
        GROK_OAUTH_TOKEN_URL,
        GROK_OAUTH_VERSION,
        GROK_TOKEN_UA,
        GROK_OAUTH_VERSION
    )

    access_token = str(oauth_credential.access_token or "").strip()
    access_payload = _decode_jwt_payload(access_token)
    sub = str(access_payload.get("sub") or access_payload.get("principal_id") or "").strip()
    expires_at = oauth_credential.expires_at
    if expires_at is None:
        exp = access_payload.get("exp")
        if isinstance(exp, (int, float)) and exp > 0:
            expires_at = datetime.fromtimestamp(exp, tz=timezone.utc)
    return {
        "type": "xai",
        "auth_kind": "oauth",
        "access_token": access_token,
        "refresh_token": str(oauth_credential.refresh_token or "").strip(),
        "token_type": "Bearer",
        "expired": _format_grok_cpa_timestamp(expires_at),
        "last_refresh": _format_grok_cpa_timestamp(oauth_credential.last_refresh_at),
        "email": item.email,
        "sub": sub,
        "base_url": GROK_OAUTH_BASE_URL,
        "token_endpoint": GROK_OAUTH_TOKEN_URL,
        "redirect_uri": GROK_OAUTH_REDIRECT_URI,
        "disabled": False,
        "headers": {
            "x-grok-client-version": GROK_OAUTH_VERSION,
            "x-xai-token-auth": "xai-grok-cli",
            "x-authenticateresponse": "authenticate-response",
            "x-grok-client-identifier": "grok-pager",
            "User-Agent": GROK_TOKEN_UA,
            "x-grok-client-version": GROK_OAUTH_VERSION,
        },
        "sso": _credential_value(item, "sso") or _credential_value(item, "sso_rw"),
    }


def _platform_export_placeholder(platform: str) -> dict:
    return {
        "platform": platform,
        "accounts": [],
    }


def _build_any2api_admin_config(items: list[AccountRecord]) -> dict:
    """Build an Any2API admin.json from a list of accounts (multi-platform)."""
    kiro_accounts = []
    grok_tokens = []
    cursor_config = {}
    blink_config = {}
    chatgpt_config = {}

    for item in items:
        if item.platform == "kiro":
            kiro_accounts.append(_make_any2api_kiro_account(item))
        elif item.platform == "grok":
            grok_tokens.append(_make_any2api_grok_token(item))
        elif item.platform == "cursor":
            # Cursor uses a single cookie-based config, take the last one
            token = _credential_value(item, "session_token", "sessionToken", "wos_session", "legacy_token")
            if token:
                cursor_config = {"cookie": f"WorkosCursorSessionToken={token}"}
        elif item.platform == "blink":
            refresh = _credential_value(item, "firebase_refresh_token", "refresh_token", "refreshToken")
            id_token = _credential_value(item, "id_token", "idToken")
            session = _credential_value(item, "session_token", "sessionToken")
            slug = _credential_value(item, "workspace_slug", "workspaceSlug")
            if refresh or id_token:
                blink_config = {
                    "refreshToken": refresh,
                    "idToken": id_token,
                    "sessionToken": session,
                    "workspaceSlug": slug,
                }
        elif item.platform == "chatgpt":
            token = _credential_value(item, "access_token", "accessToken", "legacy_token")
            if token:
                chatgpt_config = {"token": token}

    providers = {}
    if kiro_accounts:
        providers["kiroAccounts"] = kiro_accounts
    if grok_tokens:
        providers["grokTokens"] = grok_tokens
    if cursor_config:
        providers["cursorConfig"] = cursor_config
    if blink_config:
        providers["blinkConfig"] = blink_config
    if chatgpt_config:
        providers["chatgptConfig"] = chatgpt_config

    return {
        "settings": {
            "adminPassword": "changeme",
            "apiKey": "0000",
            "defaultProvider": "kiro" if kiro_accounts else "cursor",
        },
        "providers": providers,
    }


class AccountExportsService:
    def __init__(
        self,
        repository: AccountsRepository | None = None,
        oauth_repository: AccountOAuthRepository | None = None,
    ):
        self.repository = repository or AccountsRepository()
        self.oauth_repository = oauth_repository or AccountOAuthRepository()

    def _export_platform_placeholder(self, platform: str) -> ExportArtifact:
        content = json.dumps(_platform_export_placeholder(platform), ensure_ascii=False, indent=2)
        return ExportArtifact(
            filename=_timestamp_name(f"{platform}_accounts", "json"),
            media_type="application/json",
            content=content,
        )

    def export_chatgpt(self, selection: AccountExportSelection) -> ExportArtifact:
        return self._export_platform_placeholder(CHATGPT_PLATFORM)

    def export_kiro(self, selection: AccountExportSelection) -> ExportArtifact:
        return self._export_platform_placeholder("kiro")

    def export_cursor(self, selection: AccountExportSelection) -> ExportArtifact:
        return self._export_platform_placeholder("cursor")

    def export_windsurf(self, selection: AccountExportSelection) -> ExportArtifact:
        return self._export_platform_placeholder("windsurf")

    def export_anything(self, selection: AccountExportSelection) -> ExportArtifact:
        return self._export_platform_placeholder("anything")

    def export_blink(self, selection: AccountExportSelection) -> ExportArtifact:
        return self._export_platform_placeholder("blink")

    def export_cerebras(self, selection: AccountExportSelection) -> ExportArtifact:
        return self._export_platform_placeholder("cerebras")

    def export_openblocklabs(self, selection: AccountExportSelection) -> ExportArtifact:
        return self._export_platform_placeholder("openblocklabs")

    def export_tavily(self, selection: AccountExportSelection) -> ExportArtifact:
        return self._export_platform_placeholder("tavily")

    def export_trae(self, selection: AccountExportSelection) -> ExportArtifact:
        return self._export_platform_placeholder("trae")

    def export_chatgpt_json(self, selection: AccountExportSelection) -> ExportArtifact:
        items = self._load_chatgpt_items(selection)
        content = json.dumps(
            [
                {
                    "email": payload["email"],
                    "password": payload["password"],
                    "client_id": payload["client_id"],
                    "account_id": payload["account_id"],
                    "workspace_id": payload["workspace_id"],
                    "access_token": payload["access_token"],
                    "refresh_token": payload["refresh_token"],
                    "id_token": payload["id_token"],
                    "session_token": payload["session_token"],
                    "email_service": payload["email_service"],
                    "registered_at": payload["registered_at"],
                    "last_refresh": payload["last_refresh"],
                    "expires_at": payload["expires_at"],
                    "lifecycle_status": payload["lifecycle_status"],
                    "validity_status": payload["validity_status"],
                    "plan": payload["plan"],
                }
                for payload in [_chatgpt_export_payload(item) for item in items]
            ],
            ensure_ascii=False,
            indent=2,
        )
        return ExportArtifact(
            filename=_timestamp_name("accounts", "json"),
            media_type="application/json",
            content=content,
        )

    def export_chatgpt_csv(self, selection: AccountExportSelection) -> ExportArtifact:
        items = self._load_chatgpt_items(selection)
        output = io.StringIO()
        writer = csv.writer(output)
        writer.writerow(
            [
                "ID",
                "Email",
                "Password",
                "Client ID",
                "Account ID",
                "Workspace ID",
                "Access Token",
                "Refresh Token",
                "ID Token",
                "Session Token",
                "Email Service",
                "Lifecycle Status",
                "Validity Status",
                "Plan",
                "Registered At",
                "Last Refresh",
                "Expires At",
            ]
        )
        for item in items:
            payload = _chatgpt_export_payload(item)
            writer.writerow(
                [
                    payload["id"],
                    payload["email"],
                    payload["password"],
                    payload["client_id"],
                    payload["account_id"],
                    payload["workspace_id"],
                    payload["access_token"],
                    payload["refresh_token"],
                    payload["id_token"],
                    payload["session_token"],
                    payload["email_service"],
                    payload["lifecycle_status"],
                    payload["validity_status"],
                    payload["plan"],
                    payload["registered_at"] or "",
                    payload["last_refresh"] or "",
                    payload["expires_at"] or "",
                ]
            )
        return ExportArtifact(
            filename=_timestamp_name("accounts", "csv"),
            media_type="text/csv",
            content=output.getvalue(),
        )

    def export_chatgpt_sub2api(self, selection: AccountExportSelection) -> ExportArtifact:
        items = self._load_chatgpt_items(selection)
        if len(items) == 1:
            item = items[0]
            content = json.dumps(_make_sub2api_json(item), ensure_ascii=False, indent=2)
            return ExportArtifact(
                filename=f"{item.email}_sub2api.json",
                media_type="application/json",
                content=content,
            )

        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
            for item in items:
                archive.writestr(
                    f"{item.email}_sub2api.json",
                    json.dumps(_make_sub2api_json(item), ensure_ascii=False, indent=2),
                )
        buffer.seek(0)
        return ExportArtifact(
            filename=_timestamp_name("sub2api_tokens", "zip"),
            media_type="application/zip",
            content=buffer,
        )

    def export_chatgpt_cpa(self, selection: AccountExportSelection) -> ExportArtifact:
        items = self._load_chatgpt_items(selection)
        if len(items) == 1:
            item = items[0]
            content = json.dumps(_generate_cpa_token_json(item), ensure_ascii=False, indent=2)
            return ExportArtifact(
                filename=f"{item.email}.json",
                media_type="application/json",
                content=content,
            )

        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
            for item in items:
                archive.writestr(
                    f"{item.email}.json",
                    json.dumps(_generate_cpa_token_json(item), ensure_ascii=False, indent=2),
                )
        buffer.seek(0)
        return ExportArtifact(
            filename=_timestamp_name("cpa_tokens", "zip"),
            media_type="application/zip",
            content=buffer,
        )

    def _load_chatgpt_items(self, selection: AccountExportSelection) -> list[AccountRecord]:
        selection.platform = selection.platform or CHATGPT_PLATFORM
        if selection.platform != CHATGPT_PLATFORM:
            raise ValueError("仅支持 ChatGPT 账号导出")
        return self.repository.select_for_export(selection)

    # ------------------------------------------------------------------
    # Kiro → Kiro-Go CLI Proxy export
    # ------------------------------------------------------------------

    def export_kiro_go(self, selection: AccountExportSelection) -> ExportArtifact:
        """导出 Kiro 账号为 Kiro-Go CLI Proxy 兼容的 config.json 格式。"""
        selection.platform = "kiro"
        items = self.repository.select_for_export(selection)
        accounts = [_make_kiro_go_account(item) for item in items]
        config = {
            "password": "changeme",
            "port": 8080,
            "host": "0.0.0.0",
            "requireApiKey": False,
            "accounts": accounts,
        }
        content = json.dumps(config, ensure_ascii=False, indent=2)
        return ExportArtifact(
            filename=_timestamp_name("kiro_go_config", "json"),
            media_type="application/json",
            content=content,
        )

    def export_any2api(self, selection: AccountExportSelection) -> ExportArtifact:
        """导出账号为 Any2API admin.json 兼容格式。

        支持多平台：Kiro → kiroAccounts, Grok → grokTokens, Cursor/Blink/ChatGPT → 对应 config。
        """
        items = self.repository.select_for_export(selection)
        admin_config = _build_any2api_admin_config(items)
        content = json.dumps(admin_config, ensure_ascii=False, indent=2)
        return ExportArtifact(
            filename=_timestamp_name("any2api_admin", "json"),
            media_type="application/json",
            content=content,
        )

    def export_grok_sso(self, selection: AccountExportSelection) -> ExportArtifact:
        selection.platform = selection.platform or GROK_PLATFORM
        if selection.platform != GROK_PLATFORM:
            raise ValueError("Only Grok accounts can be exported as SSO")
        items = self.repository.select_for_export(selection)
        content = "\n".join(
            sso
            for item in items
            if (sso := _credential_value(item, "sso"))
        )
        return ExportArtifact(
            filename=_timestamp_name("grok_sso", "txt"),
            media_type="text/plain",
            content=content,
        )

    def export_grok_cpa(self, selection: AccountExportSelection) -> ExportArtifact:
        selection.platform = selection.platform or GROK_PLATFORM
        if selection.platform != GROK_PLATFORM:
            raise ValueError("Only Grok accounts can be exported as CPA files")
        items = self.repository.select_for_export(selection)
        oauth_by_account = {
            int(credential.account_id): credential
            for credential in self.oauth_repository.list_for_account_ids([item.id for item in items])
            if credential.platform == GROK_PLATFORM
        }
        exportable: list[tuple[AccountRecord, object]] = []
        for item in items:
            credential = oauth_by_account.get(item.id)
            if not (
                credential
                and str(credential.access_token or "").strip()
                and str(credential.refresh_token or "").strip()
            ):
                continue
            exportable.append((item, credential))
        if not exportable:
            raise ValueError("没有可导出的 Grok CPA 账号：所选账号均缺少完整 OAuth Token")

        buffer = io.BytesIO()
        used_names: dict[str, int] = {}
        with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
            for item, credential in exportable:
                payload = _grok_cpa_payload(item, credential)
                stem = f"xai-{_safe_filename_part(item.email)}"
                used_names[stem] = used_names.get(stem, 0) + 1
                suffix = "" if used_names[stem] == 1 else f"-{used_names[stem]}"
                archive.writestr(
                    f"{stem}{suffix}.json",
                    json.dumps(payload, ensure_ascii=False, separators=(",", ":")) + "\n",
                )
        buffer.seek(0)
        return ExportArtifact(
            filename=_timestamp_name("grok_cpa", "zip"),
            media_type="application/zip",
            content=buffer,
        )

    def export_grok(self, selection: AccountExportSelection) -> ExportArtifact:
        selection.platform = GROK_PLATFORM
        items = self.repository.select_for_export(selection)
        oauth_by_account: dict[int, list] = {}
        for credential in self.oauth_repository.list_for_account_ids([item.id for item in items]):
            oauth_by_account.setdefault(int(credential.account_id), []).append(credential)
        payload = {
            "schema_version": 2,
            "export_type": "full_backup",
            "platform": GROK_PLATFORM,
            "exported_at": _isoformat(datetime.now(timezone.utc)),
            "accounts": [
                _grok_export_payload(item, oauth_by_account.get(item.id, []))
                for item in items
            ],
        }
        content = json.dumps(payload, ensure_ascii=False, indent=2)
        return ExportArtifact(
            filename=_timestamp_name("grok_accounts_backup", "json"),
            media_type="application/json",
            content=content,
        )
