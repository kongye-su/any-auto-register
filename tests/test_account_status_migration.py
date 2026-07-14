from __future__ import annotations

import json

from sqlalchemy import inspect

from core import db


def test_init_db_rebuilds_legacy_account_overviews_with_three_status_fields():
    summary = {
        "lifecycle_status": "trial",
        "validity_status": "valid",
        "plan_state": "subscribed",
        "display_status": "subscribed",
        "plan": "legacy-pro",
        "plan_name": "Legacy Pro",
        "membership_type": "pro",
        "remaining_credits": "42",
        "valid": False,
    }

    with db.engine.begin() as connection:
        connection.exec_driver_sql("DROP TABLE account_overviews")
        connection.exec_driver_sql(
            """
            CREATE TABLE account_overviews (
                account_id INTEGER NOT NULL PRIMARY KEY,
                lifecycle_status VARCHAR NOT NULL,
                validity_status VARCHAR NOT NULL,
                plan_state VARCHAR NOT NULL,
                plan_name VARCHAR NOT NULL,
                display_status VARCHAR NOT NULL,
                remote_email VARCHAR NOT NULL,
                checked_at DATETIME,
                summary_json VARCHAR NOT NULL,
                created_at DATETIME NOT NULL,
                updated_at DATETIME NOT NULL,
                FOREIGN KEY(account_id) REFERENCES accounts (id)
            )
            """
        )
        connection.exec_driver_sql(
            """
            INSERT INTO accounts (id, platform, email, password, user_id, created_at, updated_at)
            VALUES (101, 'grok', 'legacy@example.com', 'secret', '', CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)
            """
        )
        connection.exec_driver_sql(
            """
            INSERT INTO account_overviews (
                account_id, lifecycle_status, validity_status, plan_state, plan_name,
                display_status, remote_email, checked_at, summary_json, created_at, updated_at
            ) VALUES (
                101, 'trial', 'valid', 'subscribed', 'Legacy Pro',
                'subscribed', 'remote@example.com', CURRENT_TIMESTAMP, ?, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP
            )
            """,
            (json.dumps(summary),),
        )

    db.init_db()

    columns = {column["name"] for column in inspect(db.engine).get_columns("account_overviews")}
    assert "plan" in columns
    assert "plan_state" not in columns
    assert "plan_name" not in columns
    assert "display_status" not in columns

    with db.engine.begin() as connection:
        row = connection.exec_driver_sql(
            """
            SELECT lifecycle_status, validity_status, plan, summary_json
            FROM account_overviews
            WHERE account_id = 101
            """
        ).mappings().one()

    assert row["lifecycle_status"] == "trial"
    assert row["validity_status"] == "valid"
    assert row["plan"] == "unknown"
    migrated_summary = json.loads(row["summary_json"])
    assert migrated_summary["lifecycle_status"] == "trial"
    assert migrated_summary["validity_status"] == "valid"
    assert migrated_summary["plan"] == "unknown"
    assert migrated_summary["valid"] is True
    assert migrated_summary["remaining_credits"] == "42"
    assert "plan_state" not in migrated_summary
    assert "display_status" not in migrated_summary
    assert "plan_name" not in migrated_summary
    assert "membership_type" not in migrated_summary
