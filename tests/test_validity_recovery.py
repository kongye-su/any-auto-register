from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import pytest
from sqlmodel import Session

from app.system.lifecycle import LifecycleService
from app.tasks.task_handlers.account_check import _run_single_account_check
from core.datetime_utils import ensure_utc_datetime
from app.platforms.platform_env import PlatformEnv
from core.schemas import Account
from platforms.operations import ActionResult, CheckResult
from db.database import AccountCredentialModel, AccountModel, AccountOAuthCredentialModel, AccountStateModel, AccountSubscriptionModel, engine
from db.config_store import config_store
from app.providers.provider_factory import proxy_pool
from platforms.chatgpt.plugin import ChatGPTPlatform
from platforms.chatgpt.token_refresh import TokenRefreshManager, TokenRefreshResult


class _AlwaysValidPlatform:
    def check_valid(self, account, env) -> CheckResult:
        return CheckResult(valid=True)


class _AlwaysInvalidPlatform:
    def check_valid(self, account, env) -> CheckResult:
        return CheckResult(valid=False)


def _create_account(*, platform: str = "chatgpt", lifecycle_status: str = "registered") -> int:
    with Session(engine) as session:
        model = AccountModel(platform=platform, email=f"{platform}@example.com", password="secret")
        session.add(model)
        session.commit()
        session.refresh(model)
        if lifecycle_status in {"invalid", "banned", "locked"}:
            session.add(AccountStateModel(account_id=model.id, account_status=lifecycle_status))
        if lifecycle_status == "trial":
            session.add(AccountSubscriptionModel(account_id=model.id, subscription_status="trial"))
        session.commit()
        return int(model.id or 0)


def _overview(account_id: int):
    with Session(engine) as session:
        return session.get(AccountStateModel, account_id)


def test_single_account_check_recovers_previously_invalid_account(monkeypatch):
    account_id = _create_account(lifecycle_status="invalid")
    monkeypatch.setattr("app.platforms.platform_runtime.get", lambda _platform: _AlwaysValidPlatform)

    valid, result = _run_single_account_check(account_id, "chatgpt")

    assert valid is True
    assert result["valid"] is True
    overview = _overview(account_id)
    assert overview.account_status == "valid"
    assert overview.checked_at


def test_lifecycle_validity_check_marks_lifecycle_invalid_when_validity_fails(monkeypatch):
    account_id = _create_account(lifecycle_status="registered")
    monkeypatch.setattr("app.platforms.platform_runtime.get", lambda _platform: _AlwaysInvalidPlatform)

    results = LifecycleService().check_accounts_validity(platform="chatgpt", limit=10)

    assert results["invalid"] == 1
    overview = _overview(account_id)
    assert overview.account_status == "invalid"
    assert overview.checked_at
    with Session(engine) as session:
        assert session.get(AccountSubscriptionModel, account_id) is None


def test_lifecycle_trial_warning_updates_only_expired_trials():
    now = datetime.now(timezone.utc)
    expired = _create_account(lifecycle_status="trial")
    soon = _create_account(lifecycle_status="trial")
    undated = _create_account(lifecycle_status="trial")
    subscribed = _create_account()
    with Session(engine) as session:
        session.get(AccountSubscriptionModel, expired).expires_at = now - timedelta(hours=1)
        session.get(AccountSubscriptionModel, soon).expires_at = now + timedelta(hours=1)
        session.add(AccountSubscriptionModel(account_id=subscribed, subscription_status="subscribed", expires_at=now))
        session.commit()

    assert LifecycleService().flag_expiring_trials() == {"warned": 1, "expired": 1, "skipped": 1}
    with Session(engine) as session:
        assert session.get(AccountSubscriptionModel, expired).subscription_status == "expired"
        assert session.get(AccountSubscriptionModel, soon).subscription_status == "trial"
        assert session.get(AccountSubscriptionModel, undated).subscription_status == "trial"
        assert session.get(AccountSubscriptionModel, subscribed).subscription_status == "subscribed"


def test_lifecycle_validity_recovers_state_and_preserves_subscription_details(monkeypatch):
    account_id = _create_account(lifecycle_status="invalid")
    expiry = datetime.now(timezone.utc)
    with Session(engine) as session:
        subscription = AccountSubscriptionModel(account_id=account_id, subscription_status="trial", expires_at=expiry)
        subscription.set_usage({"remaining_credits": 10})
        session.add(subscription)
        session.commit()

    monkeypatch.setattr("app.platforms.platform_runtime.PlatformRuntime.check_validity", lambda self, account: (
        True, {"actual_email": "remote@example.test", "subscription_status": "subscribed", "plan": "plus"},
    ))
    assert LifecycleService().check_accounts_validity()["valid"] == 1
    assert _overview(account_id).actual_email == "remote@example.test"
    assert _overview(account_id).account_status == "valid"
    with Session(engine) as session:
        subscription = session.get(AccountSubscriptionModel, account_id)
        assert subscription.subscription_status == "subscribed"
        assert subscription.subscription_plan == "plus"
        assert ensure_utc_datetime(subscription.expires_at) == expiry
        assert subscription.get_usage() == {"remaining_credits": 10}


@pytest.mark.parametrize("valid", [True, False])
def test_lifecycle_refresh_and_cpa_persist_credentials_before_validation(monkeypatch, valid):
    account_id = _create_account()
    now = datetime.now(timezone.utc)
    expiry = now + timedelta(days=2)
    with Session(engine) as session:
        credential = AccountCredentialModel(account_id=account_id)
        credential.set_data({"session_token": "old-session", "api_key": "existing-key"})
        oauth = AccountOAuthCredentialModel(account_id=account_id, refresh_token="existing-refresh", expires_at=now)
        oauth.set_extra({"client_id": "existing-client"})
        session.add_all([credential, oauth])
        session.commit()

    refresh_requests = []
    uploads = []

    def refresh(manager, session_token):
        refresh_requests.append(session_token)
        return TokenRefreshResult(
            success=True, access_token="new-access", expires_at=expiry,
            session_token=f"rotated-{len(refresh_requests)}", id_token="new-id",
        )

    monkeypatch.setattr("app.platforms.platform_runtime.get", lambda _platform: ChatGPTPlatform)
    monkeypatch.setattr(TokenRefreshManager, "refresh_by_session_token", refresh)
    def upload(payload, **settings):
        uploads.append((payload, settings))
        return True, ""

    config_store.set_many({"cpa_api_url": "https://cpa.example.test", "cpa_api_key": "fake-key"})
    monkeypatch.setattr(TokenRefreshManager, "validate_token", lambda self, token: (valid, "HTTP 401"))
    monkeypatch.setattr("platforms.chatgpt.cpa_upload.generate_token_json", lambda account: {"access_token": account.access_token})
    monkeypatch.setattr("platforms.chatgpt.cpa_upload.upload_to_cpa", upload)

    service = LifecycleService()
    assert service.refresh_expiring_tokens() == {"refreshed": 1, "failed": 0, "skipped": 0}
    assert service.refresh_expiring_tokens() == {"refreshed": 0, "failed": 0, "skipped": 1}
    assert service.refresh_and_sync_cpa() == {"refreshed": 1, "uploaded": int(valid), "dead": int(not valid), "skipped": 0, "error": 0}
    assert refresh_requests == ["old-session", "rotated-1"]
    assert len(uploads) == int(valid)
    if valid:
        assert uploads[0] == ({"access_token": "new-access"}, {"api_url": "https://cpa.example.test", "api_key": "fake-key"})
    with Session(engine) as session:
        assert session.get(AccountModel, account_id).account_type == "with_credentials"
        credential = session.get(AccountCredentialModel, account_id)
        assert credential.get_data() == {"session_token": "rotated-2", "api_key": "existing-key"}
        oauth = session.get(AccountOAuthCredentialModel, account_id)
        assert oauth.access_token == "new-access"
        assert oauth.refresh_token == "existing-refresh"
        assert oauth.get_extra() == {"id_token": "new-id", "client_id": "existing-client"}
        assert ensure_utc_datetime(oauth.expires_at) == expiry
        assert oauth.last_refresh_at is not None
        state = session.get(AccountStateModel, account_id)
        if valid:
            assert state is None
        else:
            assert state.check_error == "HTTP 401"
            assert state.account_status == "invalid"


def test_invalid_validity_forces_lifecycle_invalid_and_keeps_previous_state():
    account_id = _create_account(lifecycle_status="trial")
    with Session(engine) as session:
        model = session.get(AccountModel, account_id)
        session.add(AccountStateModel(account_id=account_id, account_status="valid"))
        session.commit()
    with Session(engine) as session:
        overview = session.get(AccountStateModel, account_id)
        subscription = session.get(AccountSubscriptionModel, account_id)

    assert overview.account_status == "valid"
    assert subscription.subscription_status == "trial"


def test_chatgpt_subscription_status_falls_back_to_wham_usage(monkeypatch):
    from platforms.chatgpt import payment

    captured_headers: dict[str, str] = {}

    class _Resp:
        def __init__(self, data=None, error: Exception | None = None):
            self._data = data
            self._error = error

        def raise_for_status(self):
            if self._error:
                raise self._error

        def json(self):
            return self._data

    def _fake_get(url, **kwargs):
        if url.endswith("/backend-api/me"):
            return _Resp(error=RuntimeError("403"))
        captured_headers.update(kwargs.get("headers") or {})
        return _Resp(data={"plan_type": "free"})

    monkeypatch.setattr(payment.cffi_requests, "get", _fake_get)
    account = type(
        "AccountStub",
        (),
        {
            "access_token": "token",
            "cookies": "",
            "id_token": json.dumps({"chatgpt_account_id": "acct-123"}),
            "extra": {},
        },
    )()

    status = payment.check_subscription_status(account)

    assert status == "free"
    assert captured_headers["Authorization"] == "Bearer token"
    assert captured_headers["Chatgpt-Account-Id"] == "acct-123"


def test_chatgpt_check_valid_uses_proxy_pool_before_direct(monkeypatch):
    from platforms.chatgpt import payment

    calls: list[str | None] = []
    proxy_events: list[tuple[str, str]] = []

    def _fake_status(account, proxy=None):
        calls.append(proxy)
        if proxy != "http://127.0.0.1:7890":
            raise RuntimeError("should use proxy first")
        return {
            "status": "free",
            "source": "backend-api/wham/usage",
            "usage": {"plan_type": "free"},
        }

    monkeypatch.setattr(payment, "fetch_subscription_status_details", _fake_status)
    monkeypatch.setattr(proxy_pool, "get_next", lambda: "http://127.0.0.1:7890")
    monkeypatch.setattr(proxy_pool, "report_success", lambda url: proxy_events.append(("success", url)))
    monkeypatch.setattr(proxy_pool, "report_fail", lambda url: proxy_events.append(("fail", url)))

    plugin = ChatGPTPlatform()
    account = type(
        "AccountStub",
        (),
        {
            "token": "token",
            "region": "",
            "extra": {
                "access_token": "token",
                "id_token": "",
                "cookies": "",
            },
        },
    )()

    with PlatformEnv(proxy_pool=proxy_pool) as env:
        result = plugin.check_valid(account, env)

    assert isinstance(result, CheckResult)
    assert result.valid is True
    assert calls == ["http://127.0.0.1:7890"]
    assert proxy_events == [("success", "http://127.0.0.1:7890")]
    assert result.overview["chatgpt_usage"] == {"plan_type": "free"}
    assert result.overview["subscription_status"] == "free"


def test_chatgpt_refresh_action_preserves_existing_id_token_and_response_data(monkeypatch):
    from platforms.chatgpt import account_status

    state = {"valid": True}
    monkeypatch.setattr(account_status, "fetch_chatgpt_account_state", lambda **kwargs: state)
    monkeypatch.setattr(TokenRefreshManager, "refresh_account", lambda self, account: TokenRefreshResult(
        success=True, access_token="new-access", refresh_token="new-refresh", id_token="new-id",
    ))

    with PlatformEnv() as env:
        result = ChatGPTPlatform().execute_action("refresh_token", Account("chatgpt", "user@example.test", ""), {}, env)

    assert result == ActionResult(
        ok=True,
        data={"access_token": "new-access", "refresh_token": "new-refresh", "account_state": state},
        oauth_tokens={"access_token": "new-access", "refresh_token": "new-refresh"},
    )
