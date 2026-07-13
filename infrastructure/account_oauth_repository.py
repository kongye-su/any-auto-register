from __future__ import annotations

from datetime import datetime, timezone

from sqlmodel import Session, select

from core.db import AccountOAuthCredentialModel, engine


class AccountOAuthRepository:
    def get(self, account_id: int, platform: str) -> AccountOAuthCredentialModel | None:
        with Session(engine) as session:
            return session.exec(
                select(AccountOAuthCredentialModel)
                .where(AccountOAuthCredentialModel.account_id == int(account_id))
                .where(AccountOAuthCredentialModel.platform == str(platform or "").strip())
            ).first()

    def save(
        self,
        *,
        account_id: int,
        platform: str,
        access_token: str,
        refresh_token: str,
        expires_at: datetime | None,
        last_refresh_at: datetime | None,
    ) -> AccountOAuthCredentialModel:
        now = datetime.now(timezone.utc)
        with Session(engine) as session:
            row = session.exec(
                select(AccountOAuthCredentialModel)
                .where(AccountOAuthCredentialModel.account_id == int(account_id))
                .where(AccountOAuthCredentialModel.platform == str(platform or "").strip())
            ).first()
            if row is None:
                row = AccountOAuthCredentialModel(
                    account_id=int(account_id),
                    platform=str(platform or "").strip(),
                    access_token=str(access_token or ""),
                    refresh_token=str(refresh_token or ""),
                    expires_at=expires_at,
                    last_refresh_at=last_refresh_at,
                    created_at=now,
                    updated_at=now,
                )
            else:
                row.access_token = str(access_token or "")
                if str(refresh_token or "").strip():
                    row.refresh_token = str(refresh_token)
                row.expires_at = expires_at
                row.last_refresh_at = last_refresh_at
                row.updated_at = now
            session.add(row)
            session.commit()
            session.refresh(row)
            return row

    def delete_for_account(self, account_id: int) -> None:
        with Session(engine) as session:
            rows = session.exec(
                select(AccountOAuthCredentialModel).where(
                    AccountOAuthCredentialModel.account_id == int(account_id)
                )
            ).all()
            for row in rows:
                session.delete(row)
            session.commit()
