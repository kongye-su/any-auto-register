from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import func
from sqlmodel import Session, select

from db.database import ApiKeyModel, ProviderSessionModel, as_utc, engine


class ProviderSessionsRepository:
    def create(self, item: ProviderSessionModel) -> ProviderSessionModel:
        item.expires_at = as_utc(item.expires_at)
        item.created_at = as_utc(item.created_at)
        if item.closed_at is not None:
            item.closed_at = as_utc(item.closed_at)
        with Session(engine, expire_on_commit=False) as session:
            session.add(item)
            session.commit()
            return item

    def get(self, session_id: str) -> ProviderSessionModel | None:
        with Session(engine) as session:
            return session.get(ProviderSessionModel, session_id)

    def update(
        self, session_id: str, *, status: str | None = None, result: dict | None = None,
        context: dict | None = None, closed_at: datetime | None = None,
    ) -> ProviderSessionModel | None:
        with Session(engine, expire_on_commit=False) as session:
            item = session.get(ProviderSessionModel, session_id)
            if item is None:
                return None
            if status is not None:
                item.status = status
            if result is not None:
                item.set_result(result)
            if context is not None:
                item.set_context(context)
            if closed_at is not None:
                item.closed_at = as_utc(closed_at)
            session.commit()
            return item

    def delete(self, session_id: str) -> bool:
        with Session(engine) as session:
            item = session.get(ProviderSessionModel, session_id)
            if item is None:
                return False
            session.delete(item)
            session.commit()
            return True

    def count_active(self, *, api_key_id: int | None = None) -> int:
        item = ProviderSessionModel
        query = select(func.count()).select_from(item).where(
            item.status == "active", item.expires_at > datetime.now(timezone.utc),
        )
        if api_key_id is not None:
            query = query.where(item.api_key_id == api_key_id)
        with Session(engine) as session:
            return session.exec(query).one()

    def list(
        self, *, provider_type: str | None = None, status: str | None = None,
        api_key_id: int | None = None, page: int = 1, page_size: int = 50,
    ):
        item = ProviderSessionModel
        filters = [column == value for column, value in (
            (item.provider_type, provider_type), (item.status, status), (item.api_key_id, api_key_id),
        ) if value is not None]
        query = (
            select(item, ApiKeyModel.name).outerjoin(ApiKeyModel, ApiKeyModel.id == item.api_key_id)
            .where(*filters).order_by(item.created_at.desc(), item.id.desc())
            .offset((page - 1) * page_size).limit(page_size)
        )
        with Session(engine) as session:
            total = session.exec(select(func.count()).select_from(item).where(*filters)).one()
            return session.exec(query).all(), total
