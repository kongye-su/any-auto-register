"""Platform-specific account import service.

Mirrors AccountExportsService: each platform has a dedicated import entrypoint.
Grok supports full 6-table backup import produced by /export/grok.
Other platforms remain placeholders until their formats are implemented.
"""

from __future__ import annotations

import json
from dataclasses import asdict
from typing import Any

from application.accounts import AccountCreateCommand
from infrastructure.accounts_repository import AccountsRepository

GROK_PLATFORM = "grok"
GROK_BACKUP_TABLES = (
    "accounts",
    "account_states",
    "account_subscriptions",
    "account_credentials",
    "account_oauth_credentials",
    "account_provider_resources",
)


class AccountImportService:
    """Import accounts for a specific platform."""

    def __init__(self, repository: AccountsRepository | None = None):
        self.repository = repository or AccountsRepository()

    def import_chatgpt(self, text: str = "") -> dict:
        return self._import_platform_placeholder("chatgpt", text)

    def import_kiro(self, text: str = "") -> dict:
        return self._import_platform_placeholder("kiro", text)

    def import_cursor(self, text: str = "") -> dict:
        return self._import_platform_placeholder("cursor", text)

    def import_windsurf(self, text: str = "") -> dict:
        return self._import_platform_placeholder("windsurf", text)

    def import_anything(self, text: str = "") -> dict:
        return self._import_platform_placeholder("anything", text)

    def import_blink(self, text: str = "") -> dict:
        return self._import_platform_placeholder("blink", text)

    def import_cerebras(self, text: str = "") -> dict:
        return self._import_platform_placeholder("cerebras", text)

    def import_openblocklabs(self, text: str = "") -> dict:
        return self._import_platform_placeholder("openblocklabs", text)

    def import_tavily(self, text: str = "") -> dict:
        return self._import_platform_placeholder("tavily", text)

    def import_trae(self, text: str = "") -> dict:
        return self._import_platform_placeholder("trae", text)

    def import_grok(self, text: str = "") -> dict:
        payloads = self._parse_grok_payloads(text)
        seen: set[tuple[str, str, str]] = set()
        duplicate_skipped = 0
        invalid_skipped = 0
        created = 0
        errors: list[str] = []

        for index, payload in enumerate(payloads, start=1):
            try:
                command = self._grok_payload_to_command(payload)
            except ValueError as exc:
                invalid_skipped += 1
                errors.append(f"item {index}: {exc}")
                continue

            identity = (command.platform, command.email, command.password)
            if identity in seen or self.repository.has_account_identity(*identity):
                duplicate_skipped += 1
                continue
            seen.add(identity)
            self.repository.create(**asdict(command))
            created += 1

        return {
            "platform": GROK_PLATFORM,
            "created": created,
            "skipped": duplicate_skipped + invalid_skipped,
            "status": "ok" if not errors else "partial",
            "message": (
                f"imported {created} grok account(s), skipped {duplicate_skipped + invalid_skipped}"
                if payloads
                else "no grok payload found"
            ),
            "received_lines": 1 if str(text or "").strip() else 0,
            "received_items": len(payloads),
            "errors": errors,
        }

    def _import_platform_placeholder(self, platform: str, text: str = "") -> dict:
        # TODO: implement platform-specific parsing and persistence.
        received_lines = [line for line in str(text or "").splitlines() if line.strip()]
        return {
            "platform": platform,
            "created": 0,
            "status": "not_implemented",
            "message": f"{platform} import is not implemented yet",
            "received_lines": len(received_lines),
        }

    def _parse_grok_payloads(self, text: str = "") -> list[dict[str, Any]]:
        raw_text = str(text or "").strip()
        if not raw_text:
            return []

        decoded = self._try_json_loads(raw_text)
        if isinstance(decoded, dict):
            # Full backup wrapper: {export_type, accounts:[...]}
            accounts = decoded.get("accounts")
            if isinstance(accounts, list):
                return [item for item in accounts if isinstance(item, dict)]
            # Single 5-table account object, or legacy flat account object.
            return [decoded]
        if isinstance(decoded, list):
            return [item for item in decoded if isinstance(item, dict)]
        return []

    def _grok_payload_to_command(self, payload: dict[str, Any]) -> AccountCreateCommand:
        account = dict(payload.get("accounts") or {})
        if not account and payload.get("email"):
            # Allow accidental top-level account fields.
            account = {
                "platform": payload.get("platform"),
                "email": payload.get("email"),
                "password": payload.get("password"),
                "user_id": payload.get("user_id"),
            }

        platform = str(account.get("platform") or GROK_PLATFORM).strip() or GROK_PLATFORM
        if platform != GROK_PLATFORM:
            raise ValueError(f"expected platform=grok, got {platform}")

        email = str(account.get("email") or "").strip()
        if not email or "@" not in email:
            raise ValueError("accounts.email is required")

        password = str(account.get("password") or "")
        extra = dict(account.get("extra") or {})
        if account.get("user_id"):
            extra["user_id"] = account["user_id"]

        state_row = dict(payload.get("account_states") or {})
        state = None
        if state_row.get("account_status") in {"valid", "invalid", "banned", "locked"}:
            state = {key: state_row[key] for key in ("account_status", "actual_email", "checked_at", "check_error") if key in state_row}
            if state.get("actual_email") == email:
                state["actual_email"] = ""

        subscription_row = dict(payload.get("account_subscriptions") or {})
        subscription = None
        if subscription_row.get("subscription_status") in {"free", "trial", "subscribed", "expired"}:
            subscription = {"subscription_status": subscription_row["subscription_status"],
                            "subscription_plan": subscription_row.get("subscription_plan", ""),
                            "expires_at": subscription_row.get("expires_at"),
                            "usage": subscription_row.get("usage") or {}}

        credential_row = payload.get("account_credentials") or {}
        credential_data = credential_row.get("data") if isinstance(credential_row, dict) else {}
        credential_data = dict(credential_data or {})
        oauth_row = payload.get("account_oauth_credentials") or {}
        if isinstance(oauth_row, list):
            oauth_row = next((item for item in oauth_row if isinstance(item, dict)), {})
        oauth = None
        if isinstance(oauth_row, dict) and (oauth_row.get("access_token") or oauth_row.get("refresh_token")):
            oauth = {key: oauth_row.get(key) for key in ("access_token", "refresh_token", "expires_at", "last_refresh_at", "status", "checked_at", "check_error")}
            oauth["extra"] = dict(oauth_row.get("extra") or {})

        resources = []
        for row in payload.get("account_provider_resources", payload.get("provider_resources", [])):
            if not isinstance(row, dict) or not row.get("provider_type") or not (row.get("provider_key") or row.get("provider_name")):
                continue
            resources.append({"provider_type": row["provider_type"], "provider_key": row.get("provider_key") or row.get("provider_name"),
                              "resource_id": row.get("resource_id") or row.get("resource_identifier") or "",
                              "resource_value": row.get("resource_value") or row.get("handle") or "",
                              "credentials": dict(row.get("credentials") or row.get("credentials_json") or {})})

        return AccountCreateCommand(
            platform=GROK_PLATFORM, email=email, password=password, account_type="with_credentials" if credential_data or oauth else "account_only",
            extra=extra, state=state, subscription=subscription,
            credentials={"data": credential_data} if credential_data else None, oauth=oauth, provider_resources=resources,
        )

    @staticmethod
    def _try_json_loads(text: str) -> Any:
        try:
            return json.loads(text)
        except Exception:
            return None
