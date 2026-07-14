from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator
import json
import os

from sqlalchemy import inspect
from sqlmodel import Session, SQLModel, create_engine

from app.account_status import sanitize_account_overview


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _default_database_url() -> str:
    database_path = Path(__file__).resolve().parent.parent / "customer_portal.db"
    return f"sqlite:///{database_path}"


DATABASE_URL = os.getenv("PORTAL_DATABASE_URL", _default_database_url())
engine = create_engine(
    DATABASE_URL,
    connect_args={"check_same_thread": False} if DATABASE_URL.startswith("sqlite") else {},
)


def init_portal_db() -> None:
    SQLModel.metadata.create_all(engine)
    _migrate_portal_accounts_status_schema()
    SQLModel.metadata.create_all(engine)


LEGACY_PORTAL_ACCOUNT_STATUS_COLUMNS = {"plan_state", "plan_name", "display_status"}
def _migrate_portal_accounts_status_schema() -> None:
    database = inspect(engine)
    if "portal_accounts" not in set(database.get_table_names()):
        return
    columns = {column["name"] for column in database.get_columns("portal_accounts")}
    if "plan" in columns and not (columns & LEGACY_PORTAL_ACCOUNT_STATUS_COLUMNS):
        return

    with engine.begin() as connection:
        rows = connection.exec_driver_sql(
            """
            SELECT
                id, platform_code, email, password,
                COALESCE(user_id, '') AS user_id,
                COALESCE(primary_token, '') AS primary_token,
                COALESCE(trial_end_time, 0) AS trial_end_time,
                COALESCE(cashier_url, '') AS cashier_url,
                COALESCE(lifecycle_status, 'registered') AS lifecycle_status,
                COALESCE(validity_status, 'unknown') AS validity_status,
                COALESCE(overview_json, '{}') AS overview_json,
                COALESCE(credentials_json, '{}') AS credentials_json,
                COALESCE(provider_accounts_json, '[]') AS provider_accounts_json,
                COALESCE(provider_resources_json, '[]') AS provider_resources_json,
                created_at, updated_at
            FROM portal_accounts
            """
        ).mappings().all()

    migrated_rows = []
    for row in rows:
        validity_status = str(row["validity_status"] or "unknown")
        lifecycle_status = (
            "invalid"
            if validity_status == "invalid"
            else str(row["lifecycle_status"] or "registered")
        )
        migrated_rows.append(
            {
                **dict(row),
                "lifecycle_status": lifecycle_status,
                "validity_status": validity_status,
                "plan": "unknown",
                "overview_json": json.dumps(
                    sanitize_account_overview(
                        row["overview_json"],
                        lifecycle_status=lifecycle_status,
                        validity_status=validity_status,
                        plan="unknown",
                    ),
                    ensure_ascii=False,
                ),
            }
        )

    with engine.begin() as connection:
        connection.exec_driver_sql("DROP TABLE IF EXISTS portal_accounts__new")
        connection.exec_driver_sql(
            """
            CREATE TABLE portal_accounts__new (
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
                plan VARCHAR NOT NULL,
                overview_json VARCHAR NOT NULL,
                credentials_json VARCHAR NOT NULL,
                provider_accounts_json VARCHAR NOT NULL,
                provider_resources_json VARCHAR NOT NULL,
                created_at DATETIME NOT NULL,
                updated_at DATETIME NOT NULL
            )
            """
        )
        if migrated_rows:
            connection.exec_driver_sql(
                """
                INSERT INTO portal_accounts__new (
                    id, platform_code, email, password, user_id, primary_token,
                    trial_end_time, cashier_url, lifecycle_status, validity_status,
                    plan, overview_json, credentials_json, provider_accounts_json,
                    provider_resources_json, created_at, updated_at
                ) VALUES (
                    :id, :platform_code, :email, :password, :user_id, :primary_token,
                    :trial_end_time, :cashier_url, :lifecycle_status, :validity_status,
                    :plan, :overview_json, :credentials_json, :provider_accounts_json,
                    :provider_resources_json, :created_at, :updated_at
                )
                """,
                migrated_rows,
            )
        connection.exec_driver_sql("DROP TABLE portal_accounts")
        connection.exec_driver_sql("ALTER TABLE portal_accounts__new RENAME TO portal_accounts")
        connection.exec_driver_sql("CREATE INDEX ix_portal_accounts_platform_code ON portal_accounts (platform_code)")
        connection.exec_driver_sql("CREATE INDEX ix_portal_accounts_email ON portal_accounts (email)")
        connection.exec_driver_sql("CREATE INDEX ix_portal_accounts_lifecycle_status ON portal_accounts (lifecycle_status)")
        connection.exec_driver_sql("CREATE INDEX ix_portal_accounts_validity_status ON portal_accounts (validity_status)")
        connection.exec_driver_sql("CREATE INDEX ix_portal_accounts_plan ON portal_accounts (plan)")


def get_session() -> Iterator[Session]:
    with Session(engine) as session:
        yield session
