from __future__ import annotations

import pytest
from sqlalchemy import inspect
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session

from db import database as db


def test_account_schema_and_sqlite_cascades():
    db.init_db()
    schema = inspect(db.engine)
    assert set(schema.get_table_names()).isdisjoint({
        "account_overviews", "provider_accounts", "provider_resources", "platform_capability_overrides",
    })
    expected = {
        "accounts": {"id", "platform", "email", "password", "account_type", "extra_json", "created_at"},
        "account_states": {"account_id", "account_status", "actual_email", "checked_at", "check_error", "updated_at"},
        "account_subscriptions": {"account_id", "subscription_status", "subscription_plan", "expires_at", "usage_json", "updated_at"},
        "account_credentials": {"account_id", "data_json", "status", "checked_at", "check_error", "updated_at"},
        "account_oauth_credentials": {"account_id", "access_token", "refresh_token", "expires_at", "last_refresh_at", "extra_json", "status", "checked_at", "check_error"},
        "account_provider_resources": {"id", "account_id", "provider_type", "provider_key", "resource_id", "resource_value", "credentials_json"},
        "provider_definitions": {"id", "provider_type", "provider_key", "label", "description", "driver_type", "category", "is_builtin", "fields_json", "metadata_json", "created_at", "updated_at"},
        "provider_settings": {"definition_id", "display_name", "enabled", "is_default", "config_json", "auth_json", "created_at", "updated_at"},
        "proxies": {"id", "url", "success_count", "fail_count", "is_active", "last_checked"},
    }
    assert {table: {column["name"] for column in schema.get_columns(table)} for table in expected} == expected
    models = {
        db.AccountStateModel: {"account_status": "valid"},
        db.AccountSubscriptionModel: {"subscription_status": "free"},
        db.AccountCredentialModel: {},
        db.AccountOAuthCredentialModel: {},
        db.AccountProviderResourceModel: {"provider_type": "mailbox", "provider_key": "fixture"},
    }
    with Session(db.engine, expire_on_commit=False) as session:
        account = db.AccountModel(platform="fixture", email="account@example.test", password="fixture")
        session.add(account)
        session.flush()
        rows = [model(account_id=account.id, **fields) for model, fields in models.items()]
        session.add_all(rows)
        session.commit()
        account_id, resource_id = account.id, rows[-1].id

    with db.engine.begin() as connection:
        assert connection.exec_driver_sql("PRAGMA foreign_keys").scalar_one() == 1
        connection.execute(db.AccountModel.__table__.delete().where(db.AccountModel.id == account_id))

    from db.provider_definitions_repository import ProviderDefinitionsRepository
    from db.database import ProviderDefinitionModel, ProviderSettingModel
    definition = ProviderDefinitionsRepository().get_by_key("sms", "herosms")
    with Session(db.engine) as session:
        if definition is None:
            definition = ProviderDefinitionModel(provider_type="fixture", provider_key="cascade", label="Cascade")
            session.add(definition)
            session.flush()
        setting = ProviderSettingModel(definition_id=definition.id, display_name="Cascade")
        session.add(setting)
        session.commit()
        definition_id = definition.id
    with db.engine.begin() as connection:
        connection.execute(ProviderDefinitionModel.__table__.delete().where(ProviderDefinitionModel.id == definition_id))
    with Session(db.engine) as session:
        assert session.get(ProviderSettingModel, definition_id) is None
    assert {item["options"].get("ondelete") for item in schema.get_foreign_keys("provider_settings")} == {"CASCADE"}

    with Session(db.engine) as session:
        for model in models:
            key = resource_id if model is db.AccountProviderResourceModel else account_id
            assert session.get(model, key) is None
        session.add(db.AccountCredentialModel(account_id=account_id))
        with pytest.raises(IntegrityError):
            session.commit()
