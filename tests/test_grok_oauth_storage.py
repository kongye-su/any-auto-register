from __future__ import annotations

from datetime import datetime, timezone

from core.account_graph import purge_account_graph
from core.db import AccountModel, AccountOAuthCredentialModel, engine
from infrastructure.account_oauth_repository import AccountOAuthRepository
from sqlmodel import Session


def _account(session: Session, *, email: str = "grok@example.com") -> AccountModel:
    account = AccountModel(platform="grok", email=email, password="secret")
    session.add(account)
    session.commit()
    session.refresh(account)
    return account


def test_save_replaces_row_by_account_and_platform():
    repository = AccountOAuthRepository()
    expires_at = datetime(2026, 7, 13, 12, tzinfo=timezone.utc)

    with Session(engine) as session:
        account = _account(session)
        first = repository.save(
            account_id=account.id,
            platform="grok",
            access_token="access-1",
            refresh_token="refresh-1",
            expires_at=expires_at,
            last_refresh_at=expires_at,
        )
        second = repository.save(
            account_id=account.id,
            platform="grok",
            access_token="access-2",
            refresh_token="",
            expires_at=expires_at,
            last_refresh_at=expires_at,
        )

    assert first.id == second.id
    stored = repository.get(account.id, "grok")
    assert stored.access_token == "access-2"
    assert stored.refresh_token == "refresh-1"


def test_purge_account_graph_deletes_oauth_row():
    repository = AccountOAuthRepository()

    with Session(engine) as session:
        account = _account(session, email="delete@example.com")
        account_id = int(account.id)
        repository.save(
            account_id=account_id,
            platform="grok",
            access_token="access",
            refresh_token="refresh",
            expires_at=None,
            last_refresh_at=None,
        )
        purge_account_graph(session, account_id)
        session.commit()

    assert repository.get(account_id, "grok") is None
