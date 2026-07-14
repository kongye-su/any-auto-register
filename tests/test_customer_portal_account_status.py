from __future__ import annotations

import inspect as python_inspect
import json

import pytest
from sqlalchemy import inspect
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine

from customer_portal_api.app import db as portal_db
from customer_portal_api.app.catalog import (
    PLATFORM_SEEDS,
    allowed_plans_for_platform,
    normalize_platform_plan,
    platform_payload,
)
from customer_portal_api.app.models import PortalAccount, PortalPlatform
from customer_portal_api.app.routers.admin import (
    AccountCreateRequest,
    AccountUpdateRequest,
    BatchExportRequest,
    export_accounts,
    list_accounts,
)
from customer_portal_api.app.services.portal import PortalService


def test_customer_portal_app_imports_from_repository_root():
    from customer_portal_api.main import app

    assert app.title == "Customer Portal API"


@pytest.fixture()
def portal_session():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    SQLModel.metadata.create_all(engine)
    with Session(engine) as session:
        session.add(PortalPlatform(platform_code="grok", display_name="Grok"))
        session.add(PortalPlatform(platform_code="cursor", display_name="Cursor"))
        session.commit()
        yield session


def test_portal_platforms_declare_and_expose_only_unknown_plan():
    assert PLATFORM_SEEDS
    assert all(seed["allowed_plans"] == ["unknown"] for seed in PLATFORM_SEEDS)
    assert platform_payload(PLATFORM_SEEDS[0])["allowed_plans"] == ["unknown"]
    assert normalize_platform_plan("grok", "enterprise") == "unknown"
    assert normalize_platform_plan("grok", "unknown") == "unknown"


def test_portal_platform_serializer_uses_declared_allowed_plans(portal_session, monkeypatch):
    grok_seed = next(seed for seed in PLATFORM_SEEDS if seed["platform_code"] == "grok")
    monkeypatch.setitem(grok_seed, "allowed_plans", ["unknown", "grok-pro"])

    service = PortalService(portal_session)

    assert allowed_plans_for_platform("grok") == ["unknown", "grok-pro"]
    grok = next(item for item in service.list_platforms() if item["name"] == "grok")
    assert grok["allowed_plans"] == ["unknown", "grok-pro"]


def test_portal_account_request_models_keep_status_fields_read_only():
    status_fields = {"lifecycle_status", "validity_status", "plan"}
    legacy_fields = {"status", "status_filter", "display_status", "plan_state", "plan_name"}

    assert status_fields.isdisjoint(AccountCreateRequest.model_fields)
    assert status_fields.isdisjoint(AccountUpdateRequest.model_fields)
    assert legacy_fields.isdisjoint(AccountCreateRequest.model_fields)
    assert legacy_fields.isdisjoint(AccountUpdateRequest.model_fields)
    assert {
        "lifecycle_status_filter",
        "validity_status_filter",
        "plan_filter",
    }.issubset(BatchExportRequest.model_fields)
    assert legacy_fields.isdisjoint(BatchExportRequest.model_fields)

    list_parameters = python_inspect.signature(list_accounts).parameters
    export_parameters = python_inspect.signature(export_accounts).parameters
    for parameters in (list_parameters, export_parameters):
        assert {"lifecycle_status", "validity_status", "plan"}.issubset(parameters)
        assert "status" not in parameters


def test_portal_account_statuses_are_read_only_and_overview_is_sanitized(portal_session):
    service = PortalService(portal_session)
    created = service.create_account(
        {
            "platform": "grok",
            "email": "readonly@grok.test",
            "password": "secret",
            "lifecycle_status": "invalid",
            "validity_status": "invalid",
            "plan": "enterprise",
            "plan_state": "subscribed",
            "display_status": "subscribed",
            "overview": {
                "lifecycle_status": "invalid",
                "validity_status": "invalid",
                "plan": "enterprise",
                "plan_state": "subscribed",
                "display_status": "subscribed",
            },
        }
    )

    assert created["lifecycle_status"] == "registered"
    assert created["validity_status"] == "unknown"
    assert created["plan"] == "unknown"
    assert "plan_state" not in created
    assert "display_status" not in created
    assert created["overview"] == {
        "lifecycle_status": "registered",
        "validity_status": "unknown",
        "plan": "unknown",
    }

    model = portal_session.get(PortalAccount, created["id"])
    model.lifecycle_status = "trial"
    model.validity_status = "valid"
    model.plan = "unknown"
    portal_session.add(model)
    portal_session.commit()

    updated = service.update_account(
        created["id"],
        {
            "lifecycle_status": "invalid",
            "validity_status": "invalid",
            "plan": "enterprise",
            "overview": {"display_status": "invalid", "remaining_credits": 12},
        },
    )
    assert updated["lifecycle_status"] == "trial"
    assert updated["validity_status"] == "valid"
    assert updated["plan"] == "unknown"
    assert updated["overview"] == {
        "remaining_credits": 12,
        "valid": True,
        "lifecycle_status": "trial",
        "validity_status": "valid",
        "plan": "unknown",
    }


def test_portal_account_filters_stats_and_export_selection_use_three_axis_contract(portal_session):
    service = PortalService(portal_session)
    first = service.create_account({"platform": "grok", "email": "first@grok.test", "password": "x"})
    second = service.create_account({"platform": "grok", "email": "second@grok.test", "password": "x"})
    third = service.create_account({"platform": "cursor", "email": "third@cursor.test", "password": "x"})

    status_values = {
        first["id"]: ("registered", "valid", "unknown"),
        second["id"]: ("invalid", "invalid", "unknown"),
        third["id"]: ("registered", "valid", "unknown"),
    }
    for account_id, (lifecycle, validity, plan) in status_values.items():
        model = portal_session.get(PortalAccount, account_id)
        model.lifecycle_status = lifecycle
        model.validity_status = validity
        model.plan = plan
        portal_session.add(model)
    portal_session.commit()

    matched = service.list_accounts(
        platform="grok",
        lifecycle_status="registered",
        validity_status="valid",
        plan="unknown",
    )
    assert [item["id"] for item in matched["items"]] == [first["id"]]
    mismatch = service.list_accounts(
        platform="grok",
        lifecycle_status="registered",
        validity_status="invalid",
        plan="unknown",
    )
    assert mismatch["total"] == 0

    stats = service.get_account_stats()
    assert set(stats) == {
        "total",
        "by_platform",
        "by_lifecycle_status",
        "by_validity_status",
        "by_plan",
    }
    assert stats["by_lifecycle_status"] == {"registered": 2, "invalid": 1}
    assert stats["by_validity_status"] == {"valid": 2, "invalid": 1}
    assert stats["by_plan"] == {"unknown": 3}

    explicit = service._select_accounts_for_export(
        {
            "platform": "grok",
            "ids": [first["id"]],
            "select_all": False,
            "lifecycle_status_filter": "invalid",
            "validity_status_filter": "invalid",
            "plan_filter": "unknown",
            "search_filter": "does-not-match",
        }
    )
    assert [item["id"] for item in explicit] == [first["id"]]

    filtered = service._select_accounts_for_export(
        {
            "platform": "grok",
            "select_all": True,
            "lifecycle_status_filter": "invalid",
            "validity_status_filter": "invalid",
            "plan_filter": "unknown",
            "search_filter": "second@",
        }
    )
    assert [item["id"] for item in filtered] == [second["id"]]


def test_portal_status_sanitizer_is_public():
    from customer_portal_api.app.account_status import sanitize_account_overview

    assert sanitize_account_overview(
        {"display_status": "invalid", "remaining_credits": 12},
        lifecycle_status="registered",
        validity_status="unknown",
        plan="unknown",
    ) == {
        "remaining_credits": 12,
        "lifecycle_status": "registered",
        "validity_status": "unknown",
        "plan": "unknown",
    }


def test_init_portal_db_rebuilds_legacy_accounts_with_three_status_fields(monkeypatch):
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    monkeypatch.setattr(portal_db, "engine", engine)
    overview = {
        "lifecycle_status": "trial",
        "validity_status": "valid",
        "plan_state": "subscribed",
        "plan_name": "Legacy Pro",
            "display_status": "subscribed",
            "remaining_credits": 42,
            "valid": False,
    }
    with engine.begin() as connection:
        connection.exec_driver_sql(
            """
            CREATE TABLE portal_accounts (
                id INTEGER NOT NULL PRIMARY KEY,
                platform_code VARCHAR NOT NULL,
                email VARCHAR NOT NULL,
                password VARCHAR NOT NULL,
                user_id VARCHAR NOT NULL,
                primary_token VARCHAR NOT NULL,
                trial_end_time INTEGER NOT NULL,
                cashier_url VARCHAR NOT NULL,
                lifecycle_status VARCHAR NOT NULL,
                validity_status VARCHAR NOT NULL,
                plan_state VARCHAR NOT NULL,
                plan_name VARCHAR NOT NULL,
                display_status VARCHAR NOT NULL,
                overview_json VARCHAR NOT NULL,
                credentials_json VARCHAR NOT NULL,
                provider_accounts_json VARCHAR NOT NULL,
                provider_resources_json VARCHAR NOT NULL,
                created_at DATETIME NOT NULL,
                updated_at DATETIME NOT NULL
            )
            """
        )
        connection.exec_driver_sql(
            """
            INSERT INTO portal_accounts (
                id, platform_code, email, password, user_id, primary_token,
                trial_end_time, cashier_url, lifecycle_status, validity_status,
                plan_state, plan_name, display_status, overview_json,
                credentials_json, provider_accounts_json, provider_resources_json,
                created_at, updated_at
            ) VALUES (
                7, 'grok', 'legacy@grok.test', 'secret', '', '', 0, '',
                'trial', 'valid', 'subscribed', 'Legacy Pro', 'subscribed', ?,
                '{}', '[]', '[]', CURRENT_TIMESTAMP, CURRENT_TIMESTAMP
            )
            """,
            (json.dumps(overview),),
        )

    portal_db.init_portal_db()

    columns = {column["name"] for column in inspect(engine).get_columns("portal_accounts")}
    assert "plan" in columns
    assert {"plan_state", "plan_name", "display_status"}.isdisjoint(columns)
    with engine.begin() as connection:
        row = connection.exec_driver_sql(
            """
            SELECT lifecycle_status, validity_status, plan, overview_json
            FROM portal_accounts WHERE id = 7
            """
        ).mappings().one()
    assert row["lifecycle_status"] == "trial"
    assert row["validity_status"] == "valid"
    assert row["plan"] == "unknown"
    migrated_overview = json.loads(row["overview_json"])
    assert migrated_overview == {
        "remaining_credits": 42,
        "valid": True,
        "lifecycle_status": "trial",
        "validity_status": "valid",
        "plan": "unknown",
    }
