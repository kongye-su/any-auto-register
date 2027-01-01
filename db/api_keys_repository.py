from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import func, or_
from sqlmodel import Session, select

from db.database import ApiKeyModel, as_utc, engine


class ApiKeysRepository:
    def create(self, key: ApiKeyModel) -> ApiKeyModel:
        with Session(engine, expire_on_commit=False) as session:
            session.add(key)
            session.commit()
            return key

    def get_by_key(self, key: str) -> ApiKeyModel | None:
        with Session(engine) as session:
            return session.exec(select(ApiKeyModel).where(ApiKeyModel.key == key)).first()

    def list(self, *, search: str | None = None, status: str | None = None, scope: str | None = None):
        key = ApiKeyModel
        query = select(key)
        if search:
            query = query.where(or_(
                key.name.icontains(search, autoescape=True),
                key.key_preview.icontains(search, autoescape=True),
            ))
        if status == "disabled":
            query = query.where(key.enabled.is_(False))
        elif status == "expired":
            query = query.where(key.enabled.is_(True), key.expires_at <= datetime.now(timezone.utc))
        elif status == "active":
            query = query.where(
                key.enabled.is_(True),
                or_(key.expires_at.is_(None), key.expires_at > datetime.now(timezone.utc)),
            )
        if scope is not None:
            scopes = func.json_each(key.scopes_json).table_valued("value")
            query = query.where(select(scopes.c.value).where(scopes.c.value == scope).correlate(key).exists())
        with Session(engine) as session:
            return session.exec(query.order_by(key.id.desc())).all()

    def update(self, key_id: int, changes: dict) -> ApiKeyModel | None:
        with Session(engine, expire_on_commit=False) as session:
            key = session.get(ApiKeyModel, key_id)
            if key is not None and changes:
                key.sqlmodel_update(changes)
                key.updated_at = datetime.now(timezone.utc)
                session.commit()
            return key

    def touch(self, key_id: int, at: datetime) -> None:
        with Session(engine) as session:
            key = session.get(ApiKeyModel, key_id)
            if key is not None:
                key.last_used_at = as_utc(at)
                session.commit()

    def delete(self, key_id: int) -> bool:
        with Session(engine) as session:
            key = session.get(ApiKeyModel, key_id)
            if key is None:
                return False
            session.delete(key)
            session.commit()
            return True
