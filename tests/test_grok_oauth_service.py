from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

import pytest

from application.grok_oauth import GrokOAuthService
from domain.accounts import AccountRecord


NOW = datetime(2026, 7, 13, 8, 0, tzinfo=timezone.utc)


@dataclass
class StoredOAuth:
    access_token: str
    refresh_token: str
    expires_at: datetime | None


class FakeRepository:
    def __init__(self, stored: StoredOAuth | None = None):
        self.stored = stored
        self.saved: list[dict] = []

    def get(self, account_id: int, platform: str):
        assert account_id == 7
        assert platform == "grok"
        return self.stored

    def save(self, **values):
        self.saved.append(values)
        return values


class FakeWorker:
    def __init__(self):
        self.authorize_calls: list[dict] = []
        self.refresh_calls: list[str] = []

    def run_with_cookies(self, **cookies):
        self.authorize_calls.append(cookies)
        return {
            "access_token": "new-access",
            "refresh_token": "new-refresh",
            "expired": "2026-07-13T10:00:00Z",
            "last_refresh": "2026-07-13T08:00:00Z",
        }


    def refresh_with_token(self, refresh_token: str):
        self.refresh_calls.append(refresh_token)
        return {
            "access_token": "refreshed-access",
            "refresh_token": "rotated-refresh",
            "expired": "2026-07-13T11:00:00Z",
            "last_refresh": "2026-07-13T08:00:00Z",
        }


class FailingRefreshWorker(FakeWorker):
    def refresh_with_token(self, refresh_token: str):
        self.refresh_calls.append(refresh_token)
        raise RuntimeError("refresh rejected")


def _account(*, credentials: list[dict] | None = None, platform: str = "grok") -> AccountRecord:
    return AccountRecord(
        id=7,
        platform=platform,
        email="grok@example.com",
        password="secret",
        credentials=credentials
        if credentials is not None
        else [
            {"key": "sso", "value": "sso-cookie"},
            {"key": "sso_rw", "value": "rw-cookie"},
        ],
    )


def _service(repository: FakeRepository, worker: FakeWorker) -> GrokOAuthService:
    return GrokOAuthService(
        repository=repository,
        worker_factory=lambda log_fn, proxy: worker,
        now_fn=lambda: NOW,
    )


def test_authorize_missing_tokens_uses_sso_credentials_and_persists_oauth():
    repository = FakeRepository()
    worker = FakeWorker()

    result = _service(repository, worker).process_account(_account(), mode="authorize")

    assert result["action"] == "authorized"
    assert worker.authorize_calls == [{"sso": "sso-cookie", "sso_rw": "rw-cookie"}]
    assert worker.refresh_calls == []
    assert repository.saved == [
        {
            "account_id": 7,
            "platform": "grok",
            "access_token": "new-access",
            "refresh_token": "new-refresh",
            "expires_at": datetime(2026, 7, 13, 10, 0, tzinfo=timezone.utc),
            "last_refresh_at": NOW,
        }
    ]


def test_authorize_passes_selected_proxy_to_worker_factory():
    repository = FakeRepository()
    worker = FakeWorker()
    created_with: list[str | None] = []
    service = GrokOAuthService(
        repository=repository,
        worker_factory=lambda log_fn, proxy: created_with.append(proxy) or worker,
        now_fn=lambda: NOW,
    )

    result = service.process_account(
        _account(),
        mode="authorize",
        proxy="http://proxy.example:8080",
    )

    assert result["action"] == "authorized"
    assert created_with == ["http://proxy.example:8080"]


def test_authorize_existing_tokens_skips_without_network_request():
    repository = FakeRepository(
        StoredOAuth("access", "refresh", NOW - timedelta(hours=1))
    )
    worker = FakeWorker()

    result = _service(repository, worker).process_account(
        _account(),
        mode="authorize",
        proxy_resolver=lambda: (_ for _ in ()).throw(
            AssertionError("skipped OAuth must not reserve a proxy")
        ),
    )

    assert result["action"] == "skipped"
    assert worker.authorize_calls == []
    assert worker.refresh_calls == []
    assert repository.saved == []


def test_refresh_expired_tokens_uses_refresh_grant_and_persists_rotation():
    repository = FakeRepository(
        StoredOAuth("old-access", "old-refresh", NOW - timedelta(seconds=1))
    )
    worker = FakeWorker()

    result = _service(repository, worker).process_account(_account(), mode="refresh")

    assert result["action"] == "refreshed"
    assert worker.authorize_calls == []
    assert worker.refresh_calls == ["old-refresh"]
    assert repository.saved[0]["access_token"] == "refreshed-access"
    assert repository.saved[0]["refresh_token"] == "rotated-refresh"
    assert repository.saved[0]["expires_at"] == datetime(2026, 7, 13, 11, 0, tzinfo=timezone.utc)


@pytest.mark.parametrize("expires_at", [NOW + timedelta(seconds=1), NOW + timedelta(hours=1)])
def test_refresh_unexpired_tokens_skips(expires_at: datetime):
    repository = FakeRepository(StoredOAuth("access", "refresh", expires_at))
    worker = FakeWorker()

    result = _service(repository, worker).process_account(_account(), mode="refresh")

    assert result["action"] == "skipped"
    assert worker.refresh_calls == []


def test_refresh_missing_token_uses_full_sso_authorization():
    repository = FakeRepository(StoredOAuth("", "old-refresh", NOW - timedelta(hours=1)))
    worker = FakeWorker()

    result = _service(repository, worker).process_account(_account(), mode="refresh")

    assert result["action"] == "authorized"
    assert worker.authorize_calls == [{"sso": "sso-cookie", "sso_rw": "rw-cookie"}]
    assert worker.refresh_calls == []


def test_refresh_failure_does_not_fallback_to_full_authorization():
    repository = FakeRepository(
        StoredOAuth("old-access", "old-refresh", NOW - timedelta(hours=1))
    )
    worker = FailingRefreshWorker()

    with pytest.raises(RuntimeError, match="refresh rejected"):
        _service(repository, worker).process_account(_account(), mode="refresh")

    assert worker.refresh_calls == ["old-refresh"]
    assert worker.authorize_calls == []
    assert repository.saved == []


def test_full_authorization_requires_both_sso_credentials():
    repository = FakeRepository()
    worker = FakeWorker()

    with pytest.raises(ValueError, match="sso_rw"):
        _service(repository, worker).process_account(
            _account(credentials=[{"key": "sso", "value": "sso-cookie"}]),
            mode="authorize",
        )


def test_service_rejects_non_grok_account():
    with pytest.raises(ValueError, match="Grok"):
        _service(FakeRepository(), FakeWorker()).process_account(
            _account(platform="chatgpt"),
            mode="authorize",
        )
