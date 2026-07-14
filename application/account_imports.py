from __future__ import annotations

"""Platform-specific account import service.

Mirrors AccountExportsService: each platform has a dedicated import entrypoint.
Grok supports full 6-table backup import produced by /export/grok.
Other platforms remain placeholders until their formats are implemented.
"""

import json
from typing import Any

from domain.accounts import AccountCreateCommand
from infrastructure.accounts_repository import AccountsRepository

GROK_PLATFORM = "grok"
GROK_BACKUP_TABLES = (
    "accounts",
    "account_overviews",
    "account_credentials",
    "account_oauth_credentials",
    "provider_accounts",
    "provider_resources",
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
            self.repository.create(command)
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
        user_id = str(account.get("user_id") or "")

        overview_row = dict(payload.get("account_overviews") or {})
        summary = overview_row.get("summary_json")
        if not isinstance(summary, dict):
            summary = dict(overview_row.get("summary") or {}) if isinstance(overview_row.get("summary"), dict) else {}
        overview = dict(summary)

        for key in (
            "lifecycle_status",
            "validity_status",
            "remote_email",
            "checked_at",
            "cashier_url",
            "region",
            "trial_end_time",
        ):
            if key in overview_row and overview_row.get(key) not in (None, ""):
                overview[key] = overview_row.get(key)

        lifecycle_status = str(
            overview_row.get("lifecycle_status")
            or overview.get("lifecycle_status")
            or "registered"
        ).strip() or "registered"
        validity_status = str(
            overview_row.get("validity_status")
            or overview.get("validity_status")
            or "unknown"
        ).strip() or "unknown"
        for key in (
            "status",
            "plan",
            "plan_state",
            "plan_name",
            "display_status",
            "membership_type",
            "individual_membership_type",
        ):
            overview.pop(key, None)
        overview["lifecycle_status"] = lifecycle_status
        overview["validity_status"] = validity_status
        overview["plan"] = "unknown"
        if validity_status == "valid":
            overview["valid"] = True
        elif validity_status == "invalid":
            overview["valid"] = False
        else:
            overview.pop("valid", None)

        credentials: dict[str, Any] = {}
        primary_token = ""
        for row in list(payload.get("account_credentials") or []):
            if not isinstance(row, dict):
                continue
            key = str(row.get("key") or "").strip()
            value = row.get("value")
            if not key or value in (None, ""):
                continue
            credentials[key] = value
            if row.get("is_primary") and not primary_token:
                primary_token = str(value)

        if not primary_token:
            primary_token = str(credentials.get("sso") or credentials.get("sso_rw") or "")

        oauth_by_platform: dict[str, dict[str, Any]] = {}
        for row in list(payload.get("account_oauth_credentials") or []):
            if not isinstance(row, dict):
                continue
            oauth_platform = str(row.get("platform") or GROK_PLATFORM).strip()
            if not oauth_platform:
                continue
            oauth_by_platform[oauth_platform] = {
                "platform": oauth_platform,
                "access_token": str(row.get("access_token") or ""),
                "refresh_token": str(row.get("refresh_token") or ""),
                "expires_at": row.get("expires_at"),
                "last_refresh_at": row.get("last_refresh_at"),
                "created_at": row.get("created_at"),
                "updated_at": row.get("updated_at"),
            }

        provider_accounts = []
        for row in list(payload.get("provider_accounts") or []):
            if not isinstance(row, dict):
                continue
            credentials_json = row.get("credentials_json")
            if not isinstance(credentials_json, dict):
                credentials_json = dict(row.get("credentials") or {}) if isinstance(row.get("credentials"), dict) else {}
            metadata_json = row.get("metadata_json")
            if not isinstance(metadata_json, dict):
                metadata_json = dict(row.get("metadata") or {}) if isinstance(row.get("metadata"), dict) else {}
            provider_accounts.append(
                {
                    "provider_type": row.get("provider_type") or "mailbox",
                    "provider_name": row.get("provider_name") or "",
                    "login_identifier": row.get("login_identifier") or "",
                    "display_name": row.get("display_name") or "",
                    "credentials": credentials_json,
                    "metadata": metadata_json,
                }
            )

        provider_resources = []
        for row in list(payload.get("provider_resources") or []):
            if not isinstance(row, dict):
                continue
            metadata_json = row.get("metadata_json")
            if not isinstance(metadata_json, dict):
                metadata_json = dict(row.get("metadata") or {}) if isinstance(row.get("metadata"), dict) else {}
            provider_resources.append(
                {
                    "provider_type": row.get("provider_type") or "mailbox",
                    "provider_name": row.get("provider_name") or "",
                    "resource_type": row.get("resource_type") or "resource",
                    "resource_identifier": row.get("resource_identifier") or "",
                    "handle": row.get("handle") or "",
                    "display_name": row.get("display_name") or "",
                    "metadata": metadata_json,
                }
            )

        cashier_url = str(overview.get("cashier_url") or "")
        region = str(overview.get("region") or "")
        trial_end_time = int(overview.get("trial_end_time") or 0)

        return AccountCreateCommand(
            platform=GROK_PLATFORM,
            email=email,
            password=password,
            user_id=user_id,
            lifecycle_status=lifecycle_status,
            validity_status=validity_status,
            plan="unknown",
            overview=overview,
            credentials=credentials,
            oauth_credentials=list(oauth_by_platform.values()),
            provider_accounts=provider_accounts,
            provider_resources=provider_resources,
            primary_token=primary_token,
            cashier_url=cashier_url,
            region=region,
            trial_end_time=trial_end_time,
        )

    @staticmethod
    def _try_json_loads(text: str) -> Any:
        try:
            return json.loads(text)
        except Exception:
            return None
