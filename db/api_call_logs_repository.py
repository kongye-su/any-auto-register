from __future__ import annotations

from datetime import datetime, timedelta, timezone

from sqlalchemy import case, delete, func, insert
from sqlmodel import Session, select

from db.database import ApiCallLogModel, ApiKeyModel, ProviderSessionModel, as_utc, engine


class ApiCallLogsRepository:
    def create(self, log: ApiCallLogModel) -> None:
        values = log.model_dump(exclude={"id"})
        values["created_at"] = as_utc(log.created_at)
        # A key or session may have been deleted while the request was in flight.
        if log.api_key_id is not None:
            values["api_key_id"] = select(ApiKeyModel.id).where(ApiKeyModel.id == log.api_key_id).scalar_subquery()
        if log.session_id is not None:
            values["session_id"] = select(ProviderSessionModel.id).where(
                ProviderSessionModel.id == log.session_id,
            ).scalar_subquery()
        with Session(engine) as session:
            session.execute(insert(ApiCallLogModel).values(**values))
            session.commit()

    def list(
        self, *, api_key_id: int | None = None, provider_type: str | None = None,
        status_group: str | None = None, status_code: int | None = None,
        request_id: str | None = None, session_id: str | None = None,
        since: datetime | None = None, page: int = 1, page_size: int = 50,
    ):
        log = ApiCallLogModel
        filters = [column == value for column, value in (
            (log.api_key_id, api_key_id), (log.provider_type, provider_type), (log.status_code, status_code),
            (log.request_id, request_id), (log.session_id, session_id),
        ) if value is not None]
        if status_group is not None:
            low = {"2xx": 200, "4xx": 400, "5xx": 500}[status_group]
            filters.append(log.status_code.between(low, low + 99))
        if since is not None:
            filters.append(log.created_at >= as_utc(since))
        query = (
            select(log, ApiKeyModel.name).outerjoin(ApiKeyModel, ApiKeyModel.id == log.api_key_id)
            .where(*filters).order_by(log.created_at.desc(), log.id.desc())
            .offset((page - 1) * page_size).limit(page_size)
        )
        with Session(engine) as session:
            total = session.exec(select(func.count()).select_from(log).where(*filters)).one()
            return session.exec(query).all(), total

    def stats(self, *, since: datetime | None = None, api_key_id: int | None = None):
        log = ApiCallLogModel
        query = select(
            func.count(log.id), func.count(case((log.status_code.between(200, 299), 1))),
            func.coalesce(func.avg(log.latency_ms), 0.0),
        )
        if since is not None:
            query = query.where(log.created_at >= as_utc(since))
        if api_key_id is not None:
            query = query.where(log.api_key_id == api_key_id)
        with Session(engine) as session:
            return session.exec(query).one()

    def counts_by_key(self, key_ids: list[int]) -> dict[int, tuple[int, int]]:
        if not key_ids:
            return {}
        log = ApiCallLogModel
        today = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
        tomorrow = today + timedelta(days=1)
        query = select(
            log.api_key_id,
            func.count(case(((log.created_at >= today) & (log.created_at < tomorrow), 1))),
            func.count(log.id),
        ).where(log.api_key_id.in_(key_ids)).group_by(log.api_key_id)
        with Session(engine) as session:
            return {key_id: (today_calls, total) for key_id, today_calls, total in session.exec(query)}

    def prune(self, before_days: int) -> int:
        cutoff = datetime.now(timezone.utc) - timedelta(days=before_days)
        with Session(engine) as session:
            result = session.execute(delete(ApiCallLogModel).where(ApiCallLogModel.created_at < cutoff))
            session.commit()
            return result.rowcount
