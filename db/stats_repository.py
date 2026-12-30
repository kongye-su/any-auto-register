from __future__ import annotations

from datetime import datetime

from sqlmodel import Session, func, select

from db.database import AccountModel, AccountStateModel, ProxyModel, TaskLog, engine


class StatsRepository:
    def overview(self):
        with Session(engine) as session:
            counts = session.exec(select(TaskLog.status, func.count()).group_by(TaskLog.status)).all()
            accounts = session.exec(select(func.count()).select_from(AccountModel)).one()
            distribution = session.exec(
                select(AccountStateModel.account_status, func.count()).group_by(AccountStateModel.account_status)
            ).all()
        return dict(counts), accounts, dict(distribution)

    def by_platform(self):
        with Session(engine) as session:
            return session.exec(select(
                TaskLog.platform, TaskLog.status, func.count(),
            ).group_by(TaskLog.platform, TaskLog.status)).all()

    def by_day(self, cutoff: datetime, platform: str):
        day = func.date(TaskLog.created_at)
        query = select(day, TaskLog.status, func.count()).where(TaskLog.created_at >= cutoff)
        if platform:
            query = query.where(TaskLog.platform == platform)
        with Session(engine) as session:
            return session.exec(query.group_by(day, TaskLog.status)).all()

    def by_proxy(self):
        with Session(engine) as session:
            return session.exec(select(
                ProxyModel.id, ProxyModel.url, ProxyModel.success_count, ProxyModel.fail_count, ProxyModel.is_active,
            ).order_by(ProxyModel.success_count.desc())).all()

    def errors(self, cutoff: datetime, platform: str, limit: int):
        count = func.count()
        query = select(TaskLog.error, count).where(
            TaskLog.status == "failed", TaskLog.created_at >= cutoff, TaskLog.error != "",
        )
        if platform:
            query = query.where(TaskLog.platform == platform)
        with Session(engine) as session:
            return session.exec(query.group_by(TaskLog.error).order_by(count.desc()).limit(limit)).all()
