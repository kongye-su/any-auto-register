from __future__ import annotations

import csv
import io
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from sqlmodel import Session, func, select

from core.datetime_utils import ensure_utc_datetime
from core.account_display import build_account_display_summary
from core.db import (
    AccountCredentialModel,
    AccountModel,
    AccountOAuthCredentialModel,
    AccountProviderResourceModel,
    AccountStateModel,
    AccountSubscriptionModel,
    engine,
    save_account,
)
from core.base_platform import Account
from core.platform_accounts import build_platform_account
from core.schemas import AccountRecord, AccountStats, RefreshedTokens


@dataclass(slots=True)
class LifecycleAccount:
    id: int
    account: Account
    status: str
    subscription_status: str
    token_expiry: datetime | None


def _filters(platform: str, filters: dict):
    conditions = []
    if platform:
        conditions.append(AccountModel.platform == platform)
    if filters.get("account_type"):
        conditions.append(AccountModel.account_type == filters["account_type"])
    if filters.get("email"):
        conditions.append(AccountModel.email.contains(filters["email"]))
    after = ensure_utc_datetime(filters.get("created_after") or None)
    before = ensure_utc_datetime(filters.get("created_before") or None)
    if after:
        conditions.append(AccountModel.created_at >= after)
    if before:
        conditions.append(AccountModel.created_at <= before)
    account_status = filters.get("account_status")
    if account_status == "unchecked":
        conditions.append(AccountStateModel.account_id.is_(None))
    elif account_status:
        conditions.append(AccountStateModel.account_status == account_status)
    for field, column in (
        ("subscription_status", AccountSubscriptionModel.subscription_status),
        ("subscription_plan", AccountSubscriptionModel.subscription_plan),
        ("credential_status", AccountCredentialModel.status),
        ("oauth_status", AccountOAuthCredentialModel.status),
    ):
        value = filters.get(field)
        if value:
            conditions.append(column == value)
    return conditions


class AccountsRepository:
    def lifecycle_accounts(self, platform: str, limit: int) -> list[LifecycleAccount]:
        query = self._joined_statement().order_by(AccountModel.created_at.desc(), AccountModel.id.desc())
        if platform:
            query = query.where(AccountModel.platform == platform)
        with Session(engine) as session:
            return [
                LifecycleAccount(
                    id=model.id,
                    account=build_platform_account(session, model),
                    status=state.account_status if state else "",
                    subscription_status=sub.subscription_status if sub else "",
                    token_expiry=ensure_utc_datetime(oauth.expires_at) if oauth else None,
                )
                for model, state, sub, _, oauth in session.exec(query.limit(limit)).all()
            ]

    def record_validity(
        self, account_id: int, valid: bool, overview: dict, *, error: str = "",
        include_subscription_usage: bool = False,
    ) -> None:
        now = datetime.now(timezone.utc)
        with Session(engine) as session:
            model = session.get(AccountModel, account_id)
            if model is None:
                return
            status = "valid" if valid else "invalid"
            state = session.get(AccountStateModel, account_id) or AccountStateModel(account_id=account_id, account_status=status)
            state.account_status = status
            state.checked_at = state.updated_at = now
            state.check_error = error or str(overview.get("check_error") or "")
            if not error:
                email = overview.get("actual_email") or overview.get("remote_email")
                state.actual_email = str(email) if email and email != model.email else ""
            session.add(state)

            statuses = {"free", "trial", "subscribed", "expired"}
            plan = str(overview.get("plan") or "")
            sub_status = str(overview.get("subscription_status") or overview.get("plan_state") or "").lower()
            if sub_status not in statuses:
                inferred_plan = plan if include_subscription_usage else str(overview.get("lifecycle_status") or "")
                sub_status = {"basic": "trial", "super": "subscribed", "heavy": "subscribed"}.get(inferred_plan.lower(), "")
            sub = session.get(AccountSubscriptionModel, account_id)
            if include_subscription_usage:
                if not sub_status and valid and sub is None:
                    sub_status = "free"
                if plan.lower() == "unknown":
                    plan = ""
            if sub_status in statuses or (include_subscription_usage and plan):
                sub = sub or AccountSubscriptionModel(account_id=account_id, subscription_status="free")
                if sub_status:
                    sub.subscription_status = sub_status
                if plan:
                    sub.subscription_plan = plan
                if include_subscription_usage:
                    usage_fields = {
                        "chatgpt_usage", "remaining_credits", "usage_total", "plan_credits", "days_until_reset",
                        "next_reset_at", "usage_models", "usage_breakdowns", "quota_note",
                    }
                    usage = {key: overview[key] for key in usage_fields if key in overview}
                    sub.set_usage({**sub.get_usage(), **usage})
                sub.updated_at = now
                session.add(sub)
            session.commit()

    def get_platform_account(self, account_id: int) -> Account | None:
        with Session(engine) as session:
            model = session.get(AccountModel, account_id)
            return build_platform_account(session, model) if model else None

    def save_registered_account(self, account: Account) -> int:
        return int(save_account(account).id)

    def save_refreshed_tokens(self, account_id: int, tokens: RefreshedTokens) -> bool:
        now = datetime.now(timezone.utc)
        with Session(engine) as session:
            model = session.get(AccountModel, account_id)
            if model is None:
                return False
            oauth = session.get(AccountOAuthCredentialModel, account_id) or AccountOAuthCredentialModel(account_id=account_id)
            oauth.access_token = tokens.access_token
            if tokens.refresh_token:
                oauth.refresh_token = tokens.refresh_token
            if tokens.id_token:
                oauth.set_extra({**oauth.get_extra(), "id_token": tokens.id_token})
            oauth.expires_at = ensure_utc_datetime(tokens.expires_at)
            oauth.last_refresh_at = now
            model.account_type = "with_credentials"
            session.add_all([model, oauth])
            if tokens.session_token:
                credential = session.get(AccountCredentialModel, account_id) or AccountCredentialModel(account_id=account_id)
                credential.set_data({**credential.get_data(), "session_token": tokens.session_token})
                credential.updated_at = now
                session.add(credential)
            session.commit()
            return True

    def flag_expiring_trials(self, *, hours_warning: int) -> dict[str, int]:
        now = datetime.now(timezone.utc)
        warning_at = now + timedelta(hours=hours_warning)
        results = {"warned": 0, "expired": 0, "skipped": 0}
        with Session(engine) as session:
            trials = session.exec(select(AccountSubscriptionModel).where(AccountSubscriptionModel.subscription_status == "trial"))
            for trial in trials:
                expiry = ensure_utc_datetime(trial.expires_at)
                if expiry is not None and expiry <= now:
                    trial.subscription_status = "expired"
                    trial.updated_at = now
                    results["expired"] += 1
                elif expiry is not None and expiry <= warning_at:
                    results["warned"] += 1
                else:
                    results["skipped"] += 1
            session.commit()
        return results

    @staticmethod
    def _load_records(session: Session, models: list[AccountModel]) -> list[AccountRecord]:
        ids = [model.id for model in models if model.id]
        if not ids:
            return []
        rows = session.exec(AccountsRepository._joined_statement().where(AccountModel.id.in_(ids))).all()
        rows_by_id = {row[0].id: row for row in rows}
        resources = session.exec(select(AccountProviderResourceModel).where(AccountProviderResourceModel.account_id.in_(ids)).order_by(AccountProviderResourceModel.id)).all()
        grouped = {}
        for resource in resources:
            grouped.setdefault(resource.account_id, []).append(resource)
        return [AccountsRepository._record(session, rows_by_id[model.id], grouped.get(model.id, [])) for model in models if model.id in rows_by_id]

    @staticmethod
    def _joined_statement():
        return (
            select(AccountModel, AccountStateModel, AccountSubscriptionModel, AccountCredentialModel, AccountOAuthCredentialModel)
            .outerjoin(AccountStateModel, AccountStateModel.account_id == AccountModel.id)
            .outerjoin(AccountSubscriptionModel, AccountSubscriptionModel.account_id == AccountModel.id)
            .outerjoin(AccountCredentialModel, AccountCredentialModel.account_id == AccountModel.id)
            .outerjoin(AccountOAuthCredentialModel, AccountOAuthCredentialModel.account_id == AccountModel.id)
        )

    @staticmethod
    def _record(session: Session, row, resources=None) -> AccountRecord:
        model, state, subscription, credentials, oauth = row
        resources = resources if resources is not None else session.exec(select(AccountProviderResourceModel).where(AccountProviderResourceModel.account_id == model.id).order_by(AccountProviderResourceModel.id)).all()
        resource_data = [
            {"id": item.id, "provider_type": item.provider_type, "provider_key": item.provider_key,
             "resource_id": item.resource_id, "resource_value": item.resource_value,
             "credentials": item.get_credentials()}
            for item in resources
        ]
        state_data = None if state is None else {
            "account_status": state.account_status, "actual_email": state.actual_email,
            "checked_at": state.checked_at, "check_error": state.check_error, "updated_at": state.updated_at,
        }
        subscription_data = None if subscription is None else {
            "subscription_status": subscription.subscription_status,
            "subscription_plan": subscription.subscription_plan, "expires_at": subscription.expires_at,
            "usage": subscription.get_usage(), "updated_at": subscription.updated_at,
        }
        credential_data = None if credentials is None else {
            "data": credentials.get_data(), "status": credentials.status, "checked_at": credentials.checked_at,
            "check_error": credentials.check_error, "updated_at": credentials.updated_at,
        }
        oauth_data = None if oauth is None else {
            "access_token": oauth.access_token, "refresh_token": oauth.refresh_token,
            "expires_at": oauth.expires_at, "last_refresh_at": oauth.last_refresh_at,
            "extra": oauth.get_extra(), "status": oauth.status, "checked_at": oauth.checked_at,
            "check_error": oauth.check_error,
        }
        summary = build_account_display_summary(platform=model.platform, email=model.email, state=state_data, subscription=subscription_data, credentials=credential_data, oauth=oauth_data, provider_resources=resource_data)
        return AccountRecord(
            int(model.id or 0), model.platform, model.email, model.password, model.account_type,
            model.get_extra(), model.created_at, state_data, subscription_data, credential_data,
            oauth_data, resource_data, summary,
        )

    def has_account_identity(self, platform: str, email: str, password: str) -> bool:
        with Session(engine) as session:
            return session.exec(select(AccountModel.id).where(
                AccountModel.platform == platform, AccountModel.email == email, AccountModel.password == password
            )).first() is not None

    def list(
        self, *, platform: str = "", page: int = 1, page_size: int = 20,
        sort_by: str = "created_at", sort_order: str = "desc", **filters,
    ) -> tuple[int, list[AccountRecord]]:
        page, page_size = max(page, 1), max(page_size, 1)
        conditions = _filters(platform, filters)
        statement = self._joined_statement().where(*conditions)
        sort_column = AccountModel.email if sort_by == "email" else AccountModel.created_at
        ordering = (sort_column.asc(), AccountModel.id.asc()) if sort_order == "asc" else (sort_column.desc(), AccountModel.id.desc())
        count_statement = select(func.count(func.distinct(AccountModel.id))).select_from(AccountModel)
        for model, column in (
            (AccountStateModel, AccountStateModel.account_id),
            (AccountSubscriptionModel, AccountSubscriptionModel.account_id),
            (AccountCredentialModel, AccountCredentialModel.account_id),
            (AccountOAuthCredentialModel, AccountOAuthCredentialModel.account_id),
        ):
            count_statement = count_statement.outerjoin(model, column == AccountModel.id)
        with Session(engine) as session:
            total = int(session.exec(count_statement.where(*conditions)).one() or 0)
            rows = session.exec(statement.order_by(*ordering).offset((page - 1) * page_size).limit(page_size)).all()
            ids = [row[0].id for row in rows]
            resources = session.exec(select(AccountProviderResourceModel).where(AccountProviderResourceModel.account_id.in_(ids)).order_by(AccountProviderResourceModel.id)).all() if ids else []
            grouped = {}
            for resource in resources:
                grouped.setdefault(resource.account_id, []).append(resource)
            return total, [self._record(session, row, grouped.get(row[0].id, [])) for row in rows]

    def get(self, account_id: int) -> AccountRecord | None:
        with Session(engine) as session:
            row = session.exec(self._joined_statement().where(AccountModel.id == account_id)).first()
            return self._record(session, row) if row else None

    def select_ids_for_platform(self, platform: str, account_ids: list[int]) -> list[int]:
        with Session(engine) as session:
            statement = select(AccountModel.id).where(AccountModel.platform == platform).order_by(AccountModel.created_at.desc(), AccountModel.id.desc())
            if account_ids:
                statement = statement.where(AccountModel.id.in_(account_ids))
            return [int(value) for value in session.exec(statement).all()]

    def select_for_export(
        self, *, platform: str = "", ids: list[int] | None = None, select_all: bool = False, **filters,
    ) -> list[AccountRecord]:
        conditions = _filters(platform, filters if select_all else {})
        if ids and not select_all:
            conditions.append(AccountModel.id.in_(ids))
        with Session(engine) as session:
            rows = session.exec(self._joined_statement().where(*conditions).order_by(AccountModel.created_at.desc(), AccountModel.id.desc())).all()
            ids = [row[0].id for row in rows]
            resources = session.exec(select(AccountProviderResourceModel).where(AccountProviderResourceModel.account_id.in_(ids)).order_by(AccountProviderResourceModel.id)).all() if ids else []
            grouped = {}
            for resource in resources:
                grouped.setdefault(resource.account_id, []).append(resource)
            return [self._record(session, row, grouped.get(row[0].id, [])) for row in rows]

    @staticmethod
    def _write_children(
        session: Session, model: AccountModel, *, state: dict | None = None,
        subscription: dict | None = None, credentials: dict | None = None,
        oauth: dict | None = None, provider_resources: list[dict] | None = None,
    ) -> None:
        if state is not None:
            data = state
            state = session.get(AccountStateModel, model.id) or AccountStateModel(account_id=model.id, account_status="valid")
            state.account_status = data.get("account_status", state.account_status)
            actual_email = data.get("actual_email", state.actual_email)
            state.actual_email = actual_email if actual_email != model.email else ""
            state.checked_at = ensure_utc_datetime(data.get("checked_at")) or state.checked_at
            state.check_error = str(data.get("check_error") or "")
            session.add(state)
        if subscription is not None:
            data = subscription
            status = data.get("subscription_status", "free")
            if status not in {"free", "trial", "subscribed", "expired"}:
                raise ValueError("invalid subscription_status")
            subscription = session.get(AccountSubscriptionModel, model.id) or AccountSubscriptionModel(account_id=model.id, subscription_status=status)
            subscription.subscription_status = status
            subscription.subscription_plan = str(data.get("subscription_plan") or "")
            subscription.expires_at = ensure_utc_datetime(data.get("expires_at"))
            allowed = {"chatgpt_usage", "remaining_credits", "usage_total", "plan_credits", "days_until_reset", "next_reset_at", "usage_models", "usage_breakdowns", "quota_note"}
            subscription.set_usage({key: value for key, value in dict(data.get("usage") or {}).items() if key in allowed})
            session.add(subscription)
        if credentials is not None:
            data = credentials
            credential_values = dict(data.get("data") or {key: value for key, value in data.items() if key not in {"status", "checked_at", "check_error"}})
            if credential_values or data.get("status") is not None:
                credentials = session.get(AccountCredentialModel, model.id) or AccountCredentialModel(account_id=model.id)
                credentials.set_data(credential_values)
                credentials.status = data.get("status")
                credentials.checked_at = ensure_utc_datetime(data.get("checked_at"))
                credentials.check_error = str(data.get("check_error") or "")
                model.account_type = "with_credentials"
                session.add(credentials)
        if oauth is not None:
            data = oauth
            if data.get("access_token") or data.get("refresh_token") or data.get("extra") or data.get("status") is not None:
                oauth = session.get(AccountOAuthCredentialModel, model.id) or AccountOAuthCredentialModel(account_id=model.id)
                oauth.access_token = str(data.get("access_token") or "")
                oauth.refresh_token = str(data.get("refresh_token") or "")
                oauth.expires_at = ensure_utc_datetime(data.get("expires_at"))
                oauth.last_refresh_at = ensure_utc_datetime(data.get("last_refresh_at"))
                oauth.set_extra(dict(data.get("extra") or {}))
                oauth.status = data.get("status")
                oauth.checked_at = ensure_utc_datetime(data.get("checked_at"))
                oauth.check_error = str(data.get("check_error") or "")
                model.account_type = "with_credentials"
                session.add(oauth)
        if provider_resources is not None:
            for old in session.exec(select(AccountProviderResourceModel).where(AccountProviderResourceModel.account_id == model.id)).all():
                session.delete(old)
            for data in provider_resources:
                resource = AccountProviderResourceModel(
                    account_id=model.id, provider_type=data["provider_type"], provider_key=data["provider_key"],
                    resource_id=str(data.get("resource_id") or ""), resource_value=str(data.get("resource_value") or ""),
                )
                resource.set_credentials(dict(data.get("credentials") or {}))
                session.add(resource)

    def create(
        self, *, platform: str, email: str, password: str, account_type: str = "account_only",
        extra: dict | None = None, **children,
    ) -> AccountRecord:
        with Session(engine) as session:
            model = AccountModel(platform=platform, email=email, password=password, account_type=account_type)
            model.set_extra(dict(extra or {}))
            session.add(model)
            session.flush()
            self._write_children(session, model, **children)
            session.commit()
            row = session.exec(self._joined_statement().where(AccountModel.id == model.id)).first()
            return self._record(session, row)

    def update(
        self, account_id: int, *, password: str | None = None, account_type: str | None = None,
        extra: dict | None = None, **children,
    ) -> AccountRecord | None:
        with Session(engine) as session:
            model = session.get(AccountModel, account_id)
            if model is None:
                return None
            if password is not None:
                model.password = password
            if account_type is not None:
                model.account_type = account_type
            if extra is not None:
                model.set_extra(extra)
            session.add(model)
            self._write_children(session, model, **children)
            session.commit()
            row = session.exec(self._joined_statement().where(AccountModel.id == model.id)).first()
            return self._record(session, row)

    def delete(self, platform: str, account_ids: list[int]) -> int:
        with Session(engine) as session:
            statement = select(AccountModel).where(AccountModel.platform == platform)
            if account_ids:
                statement = statement.where(AccountModel.id.in_(account_ids))
            models = session.exec(statement).all()
            for model in models:
                session.delete(model)
            session.commit()
            return len(models)

    def import_lines(self, platform: str, lines: list[tuple[str, str]]) -> int:
        count = 0
        with Session(engine) as session:
            for email, password in lines:
                exists = session.exec(select(AccountModel.id).where(AccountModel.platform == platform, AccountModel.email == email, AccountModel.password == password)).first()
                if email and not exists:
                    session.add(AccountModel(platform=platform, email=email, password=password))
                    count += 1
            session.commit()
        return count

    def stats(self) -> AccountStats:
        with Session(engine) as session:
            total = int(session.exec(select(func.count()).select_from(AccountModel)).one() or 0)
            by_platform = dict(session.exec(select(AccountModel.platform, func.count()).group_by(AccountModel.platform)).all())
            by_type = dict(session.exec(select(AccountModel.account_type, func.count()).group_by(AccountModel.account_type)).all())
            by_status = dict(session.exec(select(AccountStateModel.account_status, func.count()).group_by(AccountStateModel.account_status)).all())
            by_subscription = dict(session.exec(select(AccountSubscriptionModel.subscription_status, func.count()).group_by(AccountSubscriptionModel.subscription_status)).all())
            by_plan = dict(session.exec(select(AccountSubscriptionModel.subscription_plan, func.count()).where(AccountSubscriptionModel.subscription_plan != "").group_by(AccountSubscriptionModel.subscription_plan)).all())
            by_credential = dict(session.exec(select(AccountCredentialModel.status, func.count()).where(AccountCredentialModel.status.is_not(None)).group_by(AccountCredentialModel.status)).all())
            by_oauth = dict(session.exec(select(AccountOAuthCredentialModel.status, func.count()).where(AccountOAuthCredentialModel.status.is_not(None)).group_by(AccountOAuthCredentialModel.status)).all())
            return AccountStats(total, by_platform, by_type, by_status, by_subscription, by_plan, by_credential, by_oauth)

    def export_csv(self, **query) -> str:
        _, items = self.list(**{**query, "page": 1, "page_size": 100000})
        output = io.StringIO()
        writer = csv.writer(output)
        writer.writerow(["platform", "email", "password", "account_type", "created_at"])
        writer.writerows([[item.platform, item.email, item.password, item.account_type, item.created_at.isoformat() if item.created_at else ""] for item in items])
        return output.getvalue()
