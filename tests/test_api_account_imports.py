from __future__ import annotations

import json
from datetime import datetime, timezone

from application.account_imports import AccountImportService
from core.datetime_utils import ensure_utc_datetime
from core.db import AccountModel, engine
from infrastructure.account_oauth_repository import AccountOAuthRepository
from sqlmodel import Session, select


PLATFORMS = [
    "chatgpt",
    "kiro",
    "cursor",
    "windsurf",
    "anything",
    "blink",
    "cerebras",
    "openblocklabs",
    "tavily",
    "trae",
    "grok",
]


class FakeRepository:
    def __init__(self, existing: set[tuple[str, str, str]] | None = None):
        self.existing = set(existing or set())
        self.created: list[tuple[str, str, str]] = []
        self.create_kwargs = []

    def has_account_identity(self, platform: str, email: str, password: str) -> bool:
        return (platform, email, password) in self.existing

    def create(self, **fields):
        identity = (fields["platform"], fields["email"], fields["password"])
        self.create_kwargs.append(fields)
        self.created.append(identity)
        self.existing.add(identity)


def _grok_payload(email: str, password: str, *, user_id: str = "") -> dict:
    return {
        "accounts": {
            "platform": "grok",
            "email": email,
            "password": password,
            "user_id": user_id,
        },
        "account_overviews": {
            "lifecycle_status": "registered",
            "validity_status": "unknown",
            "plan": "unknown",
            "summary_json": {"cashier_url": "", "region": "", "trial_end_time": 0},
        },
        "account_credentials": [],
        "provider_accounts": [],
        "provider_resources": [],
    }


def _grok_backup(*items: dict, schema_version: int = 1) -> str:
    return json.dumps(
        {
            "schema_version": schema_version,
            "export_type": "full_backup",
            "platform": "grok",
            "accounts": list(items),
        },
        ensure_ascii=False,
    )


def test_account_import_service_methods_match_platforms():
    service = AccountImportService()
    for platform in PLATFORMS:
        method = getattr(service, f"import_{platform}")
        result = method("user@example.com password")
        assert result["platform"] == platform
        assert result["created"] == 0
        if platform == "grok":
            assert result["status"] == "ok"
            assert result["received_items"] == 0
            assert "no grok payload" in result["message"]
        else:
            assert result["status"] == "not_implemented"
            assert result["received_lines"] == 1
            assert "not implemented" in result["message"]


def test_grok_import_skips_duplicate_identity_in_same_payload():
    service = AccountImportService(repository=FakeRepository())
    payload = _grok_backup(
        _grok_payload("dup@example.com", "secret"),
        _grok_payload("dup@example.com", "secret"),
    )

    result = service.import_grok(payload)

    assert result["created"] == 1
    assert result["skipped"] == 1
    assert result["status"] == "ok"
    assert result["received_items"] == 2
    assert len(service.repository.created) == 1


def test_grok_import_skips_existing_identity_before_create():
    service = AccountImportService(repository=FakeRepository({("grok", "dup@example.com", "secret")}))
    payload = _grok_backup(_grok_payload("dup@example.com", "secret"))

    result = service.import_grok(payload)

    assert result["created"] == 0
    assert result["skipped"] == 1
    assert result["status"] == "ok"
    assert result["received_items"] == 1
    assert service.repository.created == []


def test_grok_import_allows_same_email_with_different_password():
    service = AccountImportService(repository=FakeRepository())
    payload = _grok_backup(
        _grok_payload("same@example.com", "secret-1"),
        _grok_payload("same@example.com", "secret-2"),
    )

    result = service.import_grok(payload)

    assert result["created"] == 2
    assert result["skipped"] == 0
    assert result["status"] == "ok"
    assert len(service.repository.created) == 2


def test_grok_backup_import_uses_orthogonal_status_tables():
    repository = FakeRepository()
    service = AccountImportService(repository=repository)
    item = _grok_payload("status@example.com", "secret")
    item["account_subscriptions"] = {"subscription_status": "subscribed", "subscription_plan": ""}
    item["account_subscriptions"]["subscription_status"] = "trial"

    result = service.import_grok(_grok_backup(item))

    assert result["created"] == 1
    fields = repository.create_kwargs[0]
    assert fields["state"] is None
    assert fields["subscription"]["subscription_status"] == "trial"
    assert fields["subscription"]["subscription_plan"] == ""


def test_grok_schema_v2_import_persists_oauth_credentials_with_new_account_id():
    item = _grok_payload("oauth-import@example.com", "secret")
    item["account_oauth_credentials"] = [
        {
            "id": 99,
            "account_id": 88,
            "platform": "grok",
            "access_token": "oauth-access",
            "refresh_token": "oauth-refresh",
            "expires_at": "2026-07-14T12:30:00Z",
            "last_refresh_at": "2026-07-14T11:45:00Z",
            "created_at": "2026-07-14T10:00:00Z",
            "updated_at": "2026-07-14T11:45:00Z",
        }
    ]

    result = AccountImportService().import_grok(
        _grok_backup(item, schema_version=2)
    )

    assert result["created"] == 1
    with Session(engine) as session:
        account = session.exec(
            select(AccountModel).where(AccountModel.email == "oauth-import@example.com")
        ).one()
    stored = AccountOAuthRepository().get(int(account.id or 0))
    assert stored is not None
    assert stored.account_id == account.id
    assert stored.access_token == "oauth-access"
    assert stored.refresh_token == "oauth-refresh"
    assert ensure_utc_datetime(stored.expires_at) == datetime(2026, 7, 14, 12, 30, tzinfo=timezone.utc)
    assert ensure_utc_datetime(stored.last_refresh_at) == datetime(2026, 7, 14, 11, 45, tzinfo=timezone.utc)


def test_platform_import_routes_registered():
    from api.accounts import router

    paths = {getattr(route, "path", "") for route in router.routes}
    assert "/accounts/import/grok" in paths
    assert "/accounts/import" in paths
