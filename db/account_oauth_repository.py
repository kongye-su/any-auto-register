from __future__ import annotations

from datetime import datetime

from sqlmodel import Session, select

from db.database import AccountModel, AccountOAuthCredentialModel, engine


class AccountOAuthRepository:
    def list_for_account_ids(self, account_ids: list[int]) -> list[AccountOAuthCredentialModel]:
        if not account_ids:
            return []
        with Session(engine) as session:
            return list(session.exec(
                select(AccountOAuthCredentialModel)
                .where(AccountOAuthCredentialModel.account_id.in_(account_ids))
                .order_by(AccountOAuthCredentialModel.account_id)
            ).all())

    def get(self, account_id: int) -> AccountOAuthCredentialModel | None:
        with Session(engine) as session:
            return session.get(AccountOAuthCredentialModel, account_id)

    def save(
        self,
        *,
        account_id: int,
        access_token: str,
        refresh_token: str,
        expires_at: datetime | None = None,
        last_refresh_at: datetime | None = None,
        extra: dict | None = None,
        status: str | None = None,
        checked_at: datetime | None = None,
        check_error: str = "",
    ) -> AccountOAuthCredentialModel:
        with Session(engine, expire_on_commit=False) as session:
            account = session.get(AccountModel, account_id)
            if account is None:
                raise ValueError("账号不存在")
            account.account_type = "with_credentials"
            row = session.get(AccountOAuthCredentialModel, account_id)
            if row is None:
                row = AccountOAuthCredentialModel(account_id=account_id)
            row.access_token = access_token
            row.refresh_token = refresh_token or row.refresh_token
            row.expires_at = expires_at
            row.last_refresh_at = last_refresh_at
            if extra is not None:
                row.set_extra(extra)
            if status is not None:
                if status not in {"valid", "expired", "invalid"}:
                    raise ValueError("invalid OAuth status")
                row.status = status
            row.checked_at = checked_at
            row.check_error = check_error
            session.add(row)
            session.commit()
            return row
