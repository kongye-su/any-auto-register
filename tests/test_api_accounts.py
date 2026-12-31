"""Account CRUD endpoint tests."""
from __future__ import annotations

import base64
import io
import json
import zipfile
from datetime import datetime, timedelta, timezone

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from api.accounts import router
from app.accounts.account_exports import AccountExportsService
from app.accounts.accounts import AccountExportSelection
from db.database import AccountModel, engine
from db.account_oauth_repository import AccountOAuthRepository
from db.accounts_repository import AccountsRepository
from sqlmodel import Session


EXPORT_FORMATS = {
    "json", "csv", "sub2api", "cpa", "kiro-go", "any2api", "grok-sso", "grok-cpa",
    "grok", "chatgpt", "kiro", "cursor", "windsurf", "anything", "blink", "cerebras",
    "openblocklabs", "tavily", "trae",
}


def _make_jwt(payload: dict) -> str:
    header = base64.urlsafe_b64encode(json.dumps({"alg": "none", "typ": "JWT"}).encode()).decode().rstrip("=")
    body = base64.urlsafe_b64encode(json.dumps(payload).encode()).decode().rstrip("=")
    return f"{header}.{body}.sig"


def _create_account(client, **overrides):
    payload = {
        "platform": "chatgpt",
        "email": "test@example.com",
        "password": "TestPass123!",
        **overrides,
    }
    return client.post("/api/accounts", json=payload)


def _set_account_statuses(account_id: int, *, lifecycle: str, validity: str, plan: str = "unknown"):
    from db.database import AccountStateModel, AccountSubscriptionModel
    with Session(engine) as session:
        state = session.get(AccountStateModel, account_id) or AccountStateModel(account_id=account_id, account_status="valid")
        if validity in {"valid", "invalid", "banned", "locked"}:
            state.account_status = validity
        session.add(state)
        if lifecycle in {"trial", "subscribed", "free", "expired"}:
            sub = session.get(AccountSubscriptionModel, account_id) or AccountSubscriptionModel(account_id=account_id, subscription_status=lifecycle)
            sub.subscription_status = lifecycle
            sub.subscription_plan = plan
            session.add(sub)
        session.commit()


def test_create_account(client):
    resp = _create_account(client)
    assert resp.status_code == 201
    data = resp.json()
    assert data["platform"] == "chatgpt"
    assert data["email"] == "test@example.com"
    assert "id" in data
    assert data["account_type"] == "account_only"
    assert data["state"] is None
    assert data["subscription"] is None


def test_account_statuses_are_read_only_in_create_and_patch(client):
    created = _create_account(client, state={"account_status": "valid"}, subscription={"subscription_status": "trial"})
    assert created.status_code == 201
    account_id = created.json()["id"]
    assert created.json()["state"]["account_status"] == "valid"
    assert created.json()["subscription"]["subscription_status"] == "trial"

    updated = client.patch(
        f"/api/accounts/{account_id}",
        json={
            "state": {"account_status": "banned"},
            "subscription": {"subscription_status": "expired"},
        },
    )
    assert updated.status_code == 200
    assert updated.json()["state"]["account_status"] == "banned"
    assert updated.json()["subscription"]["subscription_status"] == "expired"


def test_list_accounts_empty(client):
    resp = client.get("/api/accounts")
    assert resp.status_code == 200
    data = resp.json()
    assert data["total"] == 0
    assert data["items"] == []


def test_list_accounts_after_create(client):
    _create_account(client)
    resp = client.get("/api/accounts")
    data = resp.json()
    assert data["total"] == 1
    assert data["items"][0]["email"] == "test@example.com"


def test_list_accounts_returns_summary_fields_only(client):
    _create_account(
        client,
        credentials={"data": {"session_token": "fixture-session"}},
        provider_resources=[{"provider_type": "mailbox", "provider_key": "example", "resource_id": "fixture-id", "resource_value": "mail@example.test", "credentials": {"token": "fixture-mailbox-token"}}],
    )

    resp = client.get("/api/accounts")

    assert resp.status_code == 200
    assert set(resp.json()["items"][0]) == {
        "id", "platform", "email", "password", "account_type", "extra", "state",
        "subscription", "credentials", "oauth", "provider_resources", "display_summary", "created_at",
    }


def test_list_accounts_respects_page_size_for_large_platform(client):
    for index in range(105):
        _create_account(
            client,
            platform="grok",
            email=f"grok-{index:03d}@example.com",
            password=f"pass-{index}",
        )
    for index in range(3):
        _create_account(
            client,
            platform="cursor",
            email=f"cursor-{index:03d}@example.com",
            password=f"pass-{index}",
        )

    default_page = client.get(
        "/api/accounts",
        params={"platform": "grok"},
    )
    first_page = client.get(
        "/api/accounts",
        params={"platform": "grok", "page": 1, "page_size": 100},
    )
    first_data = first_page.json()
    second_page = client.get(
        "/api/accounts",
        params={"platform": "grok", "page": 2, "page_size": 100},
    )
    second_data = second_page.json()

    assert default_page.status_code == 200
    assert len(default_page.json()["items"]) == 30
    assert first_page.status_code == 200
    assert first_data["total"] == 105
    assert len(first_data["items"]) == 100
    assert {item["platform"] for item in first_data["items"]} == {"grok"}
    assert second_page.status_code == 200
    assert second_data["total"] == 105
    assert len(second_data["items"]) == 5
    assert {item["platform"] for item in second_data["items"]} == {"grok"}






def test_list_accounts_supports_created_time_range_filter(client):
    from datetime import datetime, timedelta, timezone
    from sqlmodel import Session, select

    from db.database import AccountModel, engine

    older = _create_account(client, platform="grok", email="older@example.com", password="pass-1")
    newer = _create_account(client, platform="grok", email="newer@example.com", password="pass-2")

    with Session(engine) as session:
        older_model = session.exec(select(AccountModel).where(AccountModel.id == older.json()["id"])).one()
        newer_model = session.exec(select(AccountModel).where(AccountModel.id == newer.json()["id"])).one()
        older_model.created_at = datetime(2026, 7, 18, 1, 0, 0, tzinfo=timezone.utc)
        newer_model.created_at = datetime(2026, 7, 18, 10, 30, 15, tzinfo=timezone.utc)
        session.add(older_model)
        session.add(newer_model)
        session.commit()

    after = "2026-07-18T08:00:00+00:00"
    before = "2026-07-18T12:00:00+00:00"
    resp = client.get(
        "/api/accounts",
        params={
            "platform": "grok",
            "created_after": after,
            "created_before": before,
            "sort_by": "created_at",
            "sort_order": "asc",
        },
    )

    assert resp.status_code == 200
    data = resp.json()
    assert data["total"] == 1
    assert [item["email"] for item in data["items"]] == ["newer@example.com"]


def test_list_accounts_supports_email_and_created_at_sort(client):
    first = _create_account(client, platform="grok", email="b-sort@example.com", password="pass-b")
    second = _create_account(client, platform="grok", email="a-sort@example.com", password="pass-a")
    third = _create_account(client, platform="grok", email="c-sort@example.com", password="pass-c")

    email_asc = client.get(
        "/api/accounts",
        params={"platform": "grok", "sort_by": "email", "sort_order": "asc"},
    )
    email_desc = client.get(
        "/api/accounts",
        params={"platform": "grok", "sort_by": "email", "sort_order": "desc"},
    )
    created_asc = client.get(
        "/api/accounts",
        params={"platform": "grok", "sort_by": "created_at", "sort_order": "asc"},
    )
    created_desc = client.get(
        "/api/accounts",
        params={"platform": "grok", "sort_by": "created_at", "sort_order": "desc"},
    )

    assert email_asc.status_code == 200
    assert [item["email"] for item in email_asc.json()["items"]] == [
        "a-sort@example.com",
        "b-sort@example.com",
        "c-sort@example.com",
    ]
    assert [item["email"] for item in email_desc.json()["items"]] == [
        "c-sort@example.com",
        "b-sort@example.com",
        "a-sort@example.com",
    ]
    assert [item["id"] for item in created_asc.json()["items"]] == [
        first.json()["id"],
        second.json()["id"],
        third.json()["id"],
    ]
    assert [item["id"] for item in created_desc.json()["items"]] == [
        third.json()["id"],
        second.json()["id"],
        first.json()["id"],
    ]


def test_accounts_repository_loads_only_requested_page_models(client, monkeypatch):
    for index in range(105):
        _create_account(
            client,
            platform="grok",
            email=f"paged-{index:03d}@example.com",
            password=f"pass-{index}",
        )

    loaded_model_counts: list[int] = []
    original_load_records = AccountsRepository._load_records

    def capture_loaded_models(session, models):
        loaded_model_counts.append(len(models))
        return original_load_records(session, models)

    monkeypatch.setattr(AccountsRepository, "_load_records", staticmethod(capture_loaded_models))

    total, items = AccountsRepository().list(platform="grok", page=1, page_size=100)

    assert total == 105
    assert len(items) == 100
    assert loaded_model_counts == []


def test_get_account_by_id(client):
    create_resp = _create_account(
        client,
        credentials={"data": {"session_token": "fixture-session-value"}},
        provider_resources=[{
            "provider_type": "mailbox", "provider_key": "example",
            "resource_id": "fixture-id", "resource_value": "mail@example.test",
        }],
    )
    account_id = create_resp.json()["id"]
    with Session(engine) as session:
        model = session.get(AccountModel, account_id)
        from db.database import AccountStateModel
        session.add(AccountStateModel(account_id=account_id, account_status="valid", actual_email="remote@example.test"))
        session.commit()
    resp = client.get(f"/api/accounts/{account_id}")
    assert resp.status_code == 200
    data = resp.json()
    assert data["email"] == "test@example.com"
    assert data["password"] == "TestPass123!"
    assert data["state"]["actual_email"] == "remote@example.test"
    assert data["oauth"] is None
    assert data["credentials"]
    assert data["provider_resources"]


def test_get_account_not_found(client):
    resp = client.get("/api/accounts/99999")
    assert resp.status_code == 404



def test_delete_accounts_by_ids(client):
    first = _create_account(client, email="delete-a@example.com").json()
    second = _create_account(client, email="delete-b@example.com").json()
    third = _create_account(client, platform="cursor", email="keep@example.com").json()

    resp = client.request(
        "DELETE", "/api/accounts",
        json={"platform": "chatgpt", "ids": [first["id"], second["id"], 999999]},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["ok"] is True
    assert data["deleted"] == 2
    assert data["requested"] == 3
    assert client.get(f"/api/accounts/{first['id']}").status_code == 404
    assert client.get(f"/api/accounts/{second['id']}").status_code == 404
    assert client.get(f"/api/accounts/{third['id']}").status_code == 200


def test_delete_accounts_platform_all_when_ids_empty(client):
    first = _create_account(client, email="all-a@example.com").json()
    second = _create_account(client, email="all-b@example.com").json()
    other = _create_account(client, platform="cursor", email="other@example.com").json()

    resp = client.request(
        "DELETE", "/api/accounts",
        json={"platform": "chatgpt", "ids": []},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["ok"] is True
    assert data["deleted"] == 2
    assert data["requested"] == 2
    assert client.get(f"/api/accounts/{first['id']}").status_code == 404
    assert client.get(f"/api/accounts/{second['id']}").status_code == 404
    assert client.get(f"/api/accounts/{other['id']}").status_code == 200


def test_delete_accounts_requires_platform(client):
    resp = client.request("DELETE", "/api/accounts", json={"platform": "", "ids": [1]})
    assert resp.status_code == 400


@pytest.mark.parametrize("selection", [{}, {"ids": [0, -1]}])
def test_batch_delete_requires_explicit_valid_ids(client, selection):
    account = _create_account(client).json()
    response = client.request("DELETE", "/api/accounts", json={"platform": "chatgpt", **selection})
    assert response.status_code == 422
    assert client.get(f"/api/accounts/{account['id']}").status_code == 200


def test_delete_one_account(client):
    account = _create_account(client, platform="cursor").json()
    path = f"/api/accounts/{account['id']}"

    response = client.delete(path)
    assert response.status_code == 200
    assert response.json() == {"ok": True, "deleted": 1, "requested": 1}
    assert client.get(path).status_code == 404
    assert client.delete(path).status_code == 404


def test_csv_export_download(client):
    _create_account(client, email="export@example.com")
    _create_account(client, platform="cursor", email="other@example.com")

    response = client.get("/api/accounts/exports", params={"platform": "chatgpt"})

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/csv")
    assert response.headers["content-disposition"] == "attachment; filename=accounts.csv"
    assert "export@example.com" in response.text
    assert "other@example.com" not in response.text


def test_export_rejects_unknown_format(client):
    response = client.post("/api/accounts/exports", json={"format": "unknown"})
    assert response.status_code == 400
    assert response.json() == {"detail": "Unknown export format: unknown"}


def test_legacy_account_export_and_delete_routes_removed():
    app = FastAPI()
    app.include_router(router, prefix="/api")
    with TestClient(app) as client:
        assert client.get("/api/accounts/export").status_code in {404, 405}
        assert client.post("/api/accounts/delete", json={}).status_code in {404, 405}
        for export_format in EXPORT_FORMATS:
            assert client.post(f"/api/accounts/export/{export_format}", json={}).status_code in {404, 405}


@pytest.mark.parametrize("export_format", sorted(EXPORT_FORMATS - {
    "kiro-go", "any2api", "grok-sso", "grok-cpa", "grok",
}))
def test_export_dispatches_remaining_formats(export_format):
    app = FastAPI()
    app.include_router(router, prefix="/api")
    with TestClient(app) as client:
        response = client.post("/api/accounts/exports", json={"format": export_format, "select_all": True})
    assert response.status_code == 200
    assert response.headers["content-disposition"].startswith("attachment; filename=")


def test_update_account(client):
    create_resp = _create_account(client)
    account_id = create_resp.json()["id"]
    patch_resp = client.patch(
        f"/api/accounts/{account_id}",
        json={"password": "NewPass456!"},
    )
    assert patch_resp.status_code == 200


def test_filter_accounts_by_platform(client):
    _create_account(client, platform="chatgpt", email="a@test.com")
    _create_account(client, platform="cursor", email="b@test.com")
    resp = client.get("/api/accounts", params={"platform": "cursor"})
    data = resp.json()
    assert data["total"] == 1
    assert data["items"][0]["platform"] == "cursor"


def test_account_filters_use_strict_and_semantics(client):
    first = _create_account(client, platform="grok", email="first@grok.test").json()["id"]
    second = _create_account(client, platform="grok", email="second@grok.test").json()["id"]
    third = _create_account(client, platform="cursor", email="third@cursor.test").json()["id"]
    _set_account_statuses(first, lifecycle="registered", validity="valid")
    _set_account_statuses(second, lifecycle="invalid", validity="invalid")
    _set_account_statuses(third, lifecycle="registered", validity="valid")

    response = client.get("/api/accounts", params={"platform": "grok", "account_status": "valid"})
    assert response.status_code == 200
    assert response.json()["total"] == 1
    assert [item["id"] for item in response.json()["items"]] == [first]

    mismatch = client.get(
        "/api/accounts",
        params={"platform": "grok", "account_status": "invalid"},
    )
    assert mismatch.json()["total"] == 1

    unknown_plan = client.get("/api/accounts", params={"platform": "grok", "subscription_plan": "not-declared"})
    assert unknown_plan.json()["total"] == 0


def test_export_filters_apply_only_to_select_all():
    repository = AccountsRepository()
    first = repository.create(platform="grok", email="selected@grok.test", password="x")
    second = repository.create(platform="grok", email="filtered@grok.test", password="x")
    _set_account_statuses(first.id, lifecycle="registered", validity="valid")
    _set_account_statuses(second.id, lifecycle="invalid", validity="invalid")

    selected = repository.select_for_export(
        platform="grok",
        ids=[first.id],
        select_all=False,
        account_status="invalid", email="does-not-match",
    )
    assert [item.id for item in selected] == [first.id]

    filtered = repository.select_for_export(
        platform="grok",
        select_all=True,
        account_status="invalid", email="filtered",
    )
    assert [item.id for item in filtered] == [second.id]


def test_account_stats(client):
    _create_account(client)
    resp = client.get("/api/accounts/stats")
    assert resp.status_code == 200
    payload = resp.json()
    assert set(payload) == {
        "total",
        "by_platform",
        "by_account_type", "by_account_status", "by_subscription_status",
        "by_subscription_plan", "by_credential_status", "by_oauth_status",
    }
    assert payload["by_account_type"] == {"account_only": 1}
    assert payload["by_account_status"] == {}
    assert payload["by_subscription_status"] == {}


def test_export_kiro_go(client):
    # Create a kiro account first
    client.post("/api/accounts", json={
        "platform": "kiro",
        "email": "kiro@test.com",
        "password": "",
    })
    resp = client.post("/api/accounts/exports", json={
        "format": "kiro-go",
        "platform": "kiro",
        "select_all": True,
    })
    assert resp.status_code == 200
    assert "kiro_go_config" in resp.headers.get("content-disposition", "")


def test_export_any2api_multi_platform(client):
    client.post("/api/accounts", json={"platform": "kiro", "email": "k@test.com", "password": ""})
    client.post("/api/accounts", json={"platform": "grok", "email": "g@test.com", "password": ""})
    client.post("/api/accounts", json={"platform": "cursor", "email": "c@test.com", "password": ""})
    resp = client.post("/api/accounts/exports", json={"format": "any2api", "select_all": True})
    assert resp.status_code == 200
    assert "any2api_admin" in resp.headers.get("content-disposition", "")


def test_export_grok_sso_selected_accounts_without_header(client):
    first = client.post(
        "/api/accounts",
        json={
            "platform": "grok",
            "email": "first@grok.test",
            "password": "",
            "credentials": {"sso": "sso_first", "sso_rw": "rw_first"},
        },
    ).json()["id"]
    client.post(
        "/api/accounts",
        json={
            "platform": "grok",
            "email": "ignored@grok.test",
            "password": "",
            "credentials": {"sso": "sso_ignored"},
        },
    )
    second = client.post(
        "/api/accounts",
        json={
            "platform": "grok",
            "email": "second@grok.test",
            "password": "",
            "credentials": {"sso": "sso_second"},
        },
    ).json()["id"]

    resp = client.post(
        "/api/accounts/exports",
        json={"format": "grok-sso", "platform": "grok", "ids": [first, second]},
    )

    assert resp.status_code == 200
    assert resp.text == "sso_second\nsso_first"
    assert "grok_sso" in resp.headers.get("content-disposition", "")


def test_export_grok_includes_registration_fields(client):
    exported = client.post(
        "/api/accounts",
        json={
            "platform": "grok",
            "email": "export@grok.test",
            "password": "secret-pass",
            "extra": {"given_name": "Ada", "family_name": "Lovelace"},
            "credentials": {"data": {"sso": "sso-token", "sso_rw": "rw-token"}},
        },
    ).json()["id"]
    expires_at = datetime(2026, 7, 14, 12, 30, tzinfo=timezone.utc)
    last_refresh_at = datetime(2026, 7, 14, 11, 45, tzinfo=timezone.utc)
    AccountOAuthRepository().save(
        account_id=exported,
        access_token="oauth-access",
        refresh_token="oauth-refresh",
        expires_at=expires_at,
        last_refresh_at=last_refresh_at,
    )
    client.post(
        "/api/accounts",
        json={
            "platform": "chatgpt",
            "email": "ignored@test.com",
            "password": "ignored",
        },
    )

    resp = client.post(
        "/api/accounts/exports",
        json={"format": "grok", "ids": [exported]},
    )

    assert resp.status_code == 200
    assert "grok_accounts" in resp.headers.get("content-disposition", "")
    payload = resp.json()
    assert payload["schema_version"] == 2
    assert payload["export_type"] == "full_backup"
    assert payload["platform"] == "grok"
    assert len(payload["accounts"]) == 1
    item = payload["accounts"][0]
    account = item["accounts"]
    credentials = item["account_credentials"]["data"]
    oauth_credentials = item["account_oauth_credentials"]
    assert account["id"] == exported
    assert account["platform"] == "grok"
    assert account["email"] == "export@grok.test"
    assert account["password"] == "secret-pass"
    assert item["account_states"]["account_status"] is None
    assert credentials["sso"] == "sso-token"
    assert credentials["sso_rw"] == "rw-token"
    assert oauth_credentials["access_token"] == "oauth-access"
    assert oauth_credentials["refresh_token"] == "oauth-refresh"
    assert item["account_provider_resources"] == []


def test_export_grok_cpa_returns_zip_with_compact_file_per_valid_account():
    repository = AccountsRepository()
    account = repository.create(
        platform="grok",
        email="cpa export@grok.test",
        password="secret",
        credentials={"sso": "sso-token", "sso_rw": "rw-token"},
    )
    access_token = _make_jwt({"sub": "grok-sub", "exp": 1777166030})
    AccountOAuthRepository().save(
        account_id=account.id,
        access_token=access_token,
        refresh_token="grok-refresh",
        expires_at=datetime(2026, 7, 15, 11, 5, 11, tzinfo=timezone.utc),
        last_refresh_at=datetime(2026, 7, 15, 10, 5, 11, tzinfo=timezone.utc),
    )

    artifact = AccountExportsService(repository).export_grok_cpa(
        AccountExportSelection(platform="grok", ids=[account.id])
    )

    assert artifact.filename.startswith("grok_cpa_")
    assert artifact.filename.endswith(".zip")
    assert artifact.media_type == "application/zip"
    assert isinstance(artifact.content, io.BytesIO)
    with zipfile.ZipFile(artifact.content) as archive:
        assert archive.namelist() == ["xai-cpa_export@grok.test.json"]
        content = archive.read("xai-cpa_export@grok.test.json").decode("utf-8")
    assert content.endswith("\n")
    assert content.count("\n") == 1
    payload = json.loads(content)
    assert payload == {
        "type": "xai",
        "auth_kind": "oauth",
        "access_token": access_token,
        "refresh_token": "grok-refresh",
        "token_type": "Bearer",
        "expired": "2026-07-15T11:05:11Z",
        "last_refresh": "2026-07-15T10:05:11Z",
        "email": "cpa export@grok.test",
        "sub": "grok-sub",
        "base_url": "https://cli-chat-proxy.grok.com/v1",
        "token_endpoint": "https://auth.x.ai/oauth2/token",
        "redirect_uri": "http://127.0.0.1:56121/callback",
        "disabled": False,
        "headers": {
            "x-grok-client-version": "0.2.93",
            "x-xai-token-auth": "xai-grok-cli",
            "x-authenticateresponse": "authenticate-response",
            "x-grok-client-identifier": "grok-pager",
            "User-Agent": "grok-pager/0.2.93 grok-shell/0.2.93 (linux; x86_64)",
        },
        "sso": "sso-token",
    }
    assert content == json.dumps(payload, ensure_ascii=False, separators=(",", ":")) + "\n"


def test_export_grok_cpa_rejects_selection_without_valid_oauth_tokens():
    repository = AccountsRepository()
    account = repository.create(
        platform="grok",
        email="missing-oauth@grok.test",
        password="secret",
        credentials={"sso": "sso-token"},
    )

    with pytest.raises(ValueError, match="没有可导出的 Grok CPA 账号"):
        AccountExportsService(repository).export_grok_cpa(
            AccountExportSelection(platform="grok", ids=[account.id])
        )


def test_export_grok_cpa_skips_accounts_without_complete_oauth_tokens():
    repository = AccountsRepository()
    valid = repository.create(
        platform="grok",
        email="valid-cpa@grok.test",
        password="secret",
        credentials={"sso": "valid-sso"},
    )
    invalid = repository.create(
        platform="grok",
        email="invalid-cpa@grok.test",
        password="secret",
        credentials={"sso": "invalid-sso"},
    )
    AccountOAuthRepository().save(
        account_id=valid.id,
        access_token=_make_jwt({"sub": "valid-sub", "exp": 1777166030}),
        refresh_token="valid-refresh",
        expires_at=datetime(2026, 7, 15, 11, 5, 11, tzinfo=timezone.utc),
        last_refresh_at=datetime(2026, 7, 15, 10, 5, 11, tzinfo=timezone.utc),
    )

    artifact = AccountExportsService(repository).export_grok_cpa(
        AccountExportSelection(platform="grok", ids=[valid.id, invalid.id])
    )

    assert isinstance(artifact.content, io.BytesIO)
    with zipfile.ZipFile(artifact.content) as archive:
        assert archive.namelist() == ["xai-valid-cpa@grok.test.json"]
        payload = json.loads(archive.read(archive.namelist()[0]))
    assert payload["email"] == "valid-cpa@grok.test"


def test_export_grok_cpa_endpoint_returns_zip_download(client):
    account_id = client.post(
        "/api/accounts",
        json={
            "platform": "grok",
            "email": "manifest@grok.test",
            "password": "secret",
            "credentials": {"sso": "sso-token"},
        },
    ).json()["id"]
    AccountOAuthRepository().save(
        account_id=account_id,
        access_token=_make_jwt({"sub": "manifest-sub", "exp": 1777166030}),
        refresh_token="manifest-refresh",
        expires_at=datetime(2026, 7, 15, 11, 5, 11, tzinfo=timezone.utc),
        last_refresh_at=datetime(2026, 7, 15, 10, 5, 11, tzinfo=timezone.utc),
    )

    response = client.post(
        "/api/accounts/exports",
        json={"format": "grok-cpa", "platform": "grok", "ids": [account_id]},
    )

    assert response.status_code == 200
    assert response.headers["content-type"] == "application/zip"
    assert "grok_cpa_" in response.headers["content-disposition"]
    with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
        assert archive.namelist() == ["xai-manifest@grok.test.json"]
        payload = json.loads(archive.read("xai-manifest@grok.test.json"))
    assert payload["sub"] == "manifest-sub"


def test_export_cpa_uses_standard_payload_schema():
    exp_timestamp = 1777166030
    expected_expired = datetime.fromtimestamp(
        exp_timestamp, tz=timezone(timedelta(hours=8))
    ).strftime("%Y-%m-%dT%H:%M:%S+08:00")
    access_token = _make_jwt({
        "exp": exp_timestamp,
        "https://api.openai.com/auth": {
            "chatgpt_account_id": "acct-standard",
        },
    })
    id_token = _make_jwt({
        "https://api.openai.com/auth": {
            "chatgpt_account_id": "acct-standard",
        },
    })
    repository = AccountsRepository()
    repository.create(
        platform="chatgpt",
        email="cpa@test.com",
        password="TestPass123!",
        extra={"user_id": "acct-standard"},
        credentials={
            "access_token": access_token,
            "refresh_token": "rt_standard",
            "id_token": id_token,
        },
    )
    service = AccountExportsService(repository)

    artifact = service.export_chatgpt_cpa(AccountExportSelection(platform="chatgpt", select_all=True))
    payload = json.loads(artifact.content)
    assert list(payload.keys()) == [
        "access_token",
        "account_id",
        "email",
        "expired",
        "id_token",
        "last_refresh",
        "refresh_token",
        "type",
    ]
    assert payload["access_token"] == access_token
    assert payload["account_id"] == "acct-standard"
    assert payload["email"] == "cpa@test.com"
    assert payload["expired"] == expected_expired
    assert payload["id_token"] == id_token
    assert payload["last_refresh"].endswith("+08:00")
    assert payload["refresh_token"] == "rt_standard"
    assert payload["type"] == "codex"


def test_export_cpa_falls_back_to_stored_user_id_for_account_id():
    repository = AccountsRepository()
    repository.create(
        platform="chatgpt",
        email="fallback@test.com",
        password="TestPass123!",
        extra={"user_id": "acct-from-user-id"},
        credentials={
            "access_token": _make_jwt({"exp": 1777166030}),
            "refresh_token": "rt_fallback",
        },
    )
    service = AccountExportsService(repository)

    artifact = service.export_chatgpt_cpa(AccountExportSelection(platform="chatgpt", select_all=True))
    payload = json.loads(artifact.content)
    assert payload["account_id"] == "acct-from-user-id"
    assert payload["refresh_token"] == "rt_fallback"
