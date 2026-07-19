from __future__ import annotations

import csv
import io
from datetime import datetime, timezone

from sqlmodel import Session, func, select

from core.datetime_utils import ensure_utc_datetime, serialize_datetime
from core.account_display import build_account_display_summary
from core.db import AccountModel, AccountOAuthCredentialModel, engine
from core.account_graph import (
    compute_account_stats,
    load_account_graphs,
    patch_account_graph,
    purge_account_graph,
    sync_account_graph,
)
from core.platform_accounts import resolve_primary_token
from domain.accounts import (
    AccountCreateCommand,
    AccountExportSelection,
    AccountImportLine,
    AccountQuery,
    AccountRecord,
    AccountStats,
    AccountUpdateCommand,
)


def _normalize_account_sort(query: AccountQuery) -> tuple[str, str]:
    sort_by = str(getattr(query, "sort_by", "") or "created_at").strip().lower()
    sort_order = str(getattr(query, "sort_order", "") or "desc").strip().lower()
    if sort_by not in {"email", "created_at"}:
        sort_by = "created_at"
    if sort_order not in {"asc", "desc"}:
        sort_order = "desc"
    return sort_by, sort_order


def _account_list_order_by(query: AccountQuery):
    sort_by, sort_order = _normalize_account_sort(query)
    column = AccountModel.email if sort_by == "email" else AccountModel.created_at
    if sort_order == "asc":
        return column.asc(), AccountModel.id.asc()
    return column.desc(), AccountModel.id.desc()



def _build_summary_updates(
    overview: dict | None,
    *,
    cashier_url: str | None = None,
    region: str | None = None,
    trial_end_time: int | None = None,
) -> dict | None:
    summary = dict(overview or {})
    if cashier_url is not None:
        summary["cashier_url"] = cashier_url
    if region is not None:
        summary["region"] = region
    if trial_end_time is not None:
        summary["trial_end_time"] = int(trial_end_time or 0)
    return summary or None


def _build_credential_updates(
    credentials: dict | None,
) -> dict | None:
    return dict(credentials or {}) or None


def _to_record(model: AccountModel, graph: dict | None = None) -> AccountRecord:
    graph = graph or {}
    overview = graph.get("overview") or {}
    lifecycle_status = graph.get("lifecycle_status") or "registered"
    validity_status = graph.get("validity_status") or "unknown"
    plan = graph.get("plan") or "unknown"
    provider_resources = list(graph.get("provider_resources") or [])
    return AccountRecord(
        id=int(model.id or 0),
        platform=model.platform,
        email=model.email,
        password=model.password,
        user_id=model.user_id,
        primary_token=resolve_primary_token(model, graph),
        trial_end_time=int(overview.get("trial_end_time") or 0),
        cashier_url=str(overview.get("cashier_url") or ""),
        lifecycle_status=lifecycle_status,
        validity_status=validity_status,
        plan=plan,
        overview=overview,
        display_summary=build_account_display_summary(
            platform=model.platform,
            email=model.email,
            lifecycle_status=lifecycle_status,
            validity_status=validity_status,
            plan=plan,
            overview=overview,
            provider_resources=provider_resources,
        ),
        credentials=list(graph.get("credentials") or []),
        provider_accounts=list(graph.get("provider_accounts") or []),
        provider_resources=provider_resources,
        created_at=model.created_at,
        updated_at=model.updated_at,
    )


class AccountsRepository:
    @staticmethod
    def _load_records(session: Session, models: list[AccountModel]) -> list[AccountRecord]:
        account_ids = [int(model.id or 0) for model in models if model.id]
        graphs = load_account_graphs(session, account_ids)
        missing = [model for model in models if int(model.id or 0) not in graphs]
        if missing:
            for model in missing:
                sync_account_graph(session, model)
            session.commit()
            graphs = load_account_graphs(session, account_ids)
        return [_to_record(model, graphs.get(int(model.id or 0), {})) for model in models]

    @staticmethod
    def _identity_exists(session: Session, platform: str, email: str, password: str) -> bool:
        return (
            session.exec(
                select(AccountModel.id)
                .where(AccountModel.platform == platform)
                .where(AccountModel.email == email)
                .where(AccountModel.password == password)
            ).first()
            is not None
        )

    def has_account_identity(self, platform: str, email: str, password: str) -> bool:
        platform = str(platform or "").strip()
        email = str(email or "").strip()
        password = str(password or "")
        if not platform or not email:
            return False
        with Session(engine) as session:
            return self._identity_exists(session, platform, email, password)

    def list(self, query: AccountQuery) -> tuple[int, list[AccountRecord]]:
        page = max(query.page, 1)
        page_size = max(query.page_size, 30)
        start = (page - 1) * page_size
        with Session(engine) as session:
            statement = select(AccountModel)
            total_statement = select(func.count()).select_from(AccountModel)
            if query.platform:
                statement = statement.where(AccountModel.platform == query.platform)
                total_statement = total_statement.where(AccountModel.platform == query.platform)
            if query.email:
                statement = statement.where(AccountModel.email.contains(query.email))
                total_statement = total_statement.where(AccountModel.email.contains(query.email))
            created_after = ensure_utc_datetime(getattr(query, "created_after", None) or None)
            if created_after is not None:
                statement = statement.where(AccountModel.created_at >= created_after)
                total_statement = total_statement.where(AccountModel.created_at >= created_after)
            created_before = ensure_utc_datetime(getattr(query, "created_before", None) or None)
            if created_before is not None:
                statement = statement.where(AccountModel.created_at <= created_before)
                total_statement = total_statement.where(AccountModel.created_at <= created_before)
            statement = statement.order_by(*_account_list_order_by(query))

            has_graph_filters = bool(query.lifecycle_status or query.validity_status or query.plan)
            if not has_graph_filters:
                total = int(session.exec(total_statement).one() or 0)
                models = session.exec(statement.offset(start).limit(page_size)).all()
                return total, self._load_records(session, models)

            models = session.exec(statement).all()
            records = self._load_records(session, models)
            if query.lifecycle_status:
                records = [item for item in records if item.lifecycle_status == query.lifecycle_status]
            if query.validity_status:
                records = [item for item in records if item.validity_status == query.validity_status]
            if query.plan:
                records = [item for item in records if item.plan == query.plan]
        total = len(records)
        end = start + page_size
        return total, records[start:end]

    def get(self, account_id: int) -> AccountRecord | None:
        with Session(engine) as session:
            model = session.get(AccountModel, account_id)
            if not model:
                return None
            records = self._load_records(session, [model])
            return records[0] if records else None

    def select_ids_for_platform(self, platform: str, account_ids: list[int]) -> list[int]:
        requested_ids = [int(account_id) for account_id in account_ids]
        with Session(engine) as session:
            if not requested_ids:
                rows = session.exec(
                    select(AccountModel.id)
                    .where(AccountModel.platform == str(platform or "").strip())
                    .order_by(AccountModel.created_at.desc(), AccountModel.id.desc())
                ).all()
                return [int(account_id) for account_id in rows]
            rows = session.exec(
                select(AccountModel.id).where(
                    AccountModel.id.in_(requested_ids),
                    AccountModel.platform == str(platform or "").strip(),
                )
            ).all()
            found_ids = {int(account_id) for account_id in rows}
            return [account_id for account_id in requested_ids if account_id in found_ids]

    def select_for_export(self, selection: AccountExportSelection) -> list[AccountRecord]:
        explicit_selection = bool(selection.ids) and not selection.select_all
        with Session(engine) as session:
            statement = select(AccountModel)
            if selection.platform:
                statement = statement.where(AccountModel.platform == selection.platform)
            if selection.search_filter and not explicit_selection:
                statement = statement.where(AccountModel.email.contains(selection.search_filter))
            if explicit_selection:
                statement = statement.where(AccountModel.id.in_(selection.ids))
            statement = statement.order_by(AccountModel.created_at.desc(), AccountModel.id.desc())
            models = session.exec(statement).all()
            records = self._load_records(session, models)
        apply_filters = not explicit_selection
        if apply_filters and selection.lifecycle_status_filter:
            records = [item for item in records if item.lifecycle_status == selection.lifecycle_status_filter]
        if apply_filters and selection.validity_status_filter:
            records = [item for item in records if item.validity_status == selection.validity_status_filter]
        if apply_filters and selection.plan_filter:
            records = [item for item in records if item.plan == selection.plan_filter]
        return records

    def create(self, command: AccountCreateCommand) -> AccountRecord:
        with Session(engine) as session:
            model = AccountModel(
                platform=command.platform,
                email=command.email,
                password=command.password,
                user_id=command.user_id,
            )
            session.add(model)
            session.commit()
            session.refresh(model)
            patch_account_graph(
                session,
                model,
                lifecycle_status=command.lifecycle_status,
                validity_status=command.validity_status,
                plan=command.plan,
                primary_token=command.primary_token or None,
                cashier_url=command.cashier_url or None,
                region=command.region or None,
                trial_end_time=command.trial_end_time or None,
                summary_updates=_build_summary_updates(
                    command.overview,
                    cashier_url=command.cashier_url or None,
                    region=command.region or None,
                    trial_end_time=command.trial_end_time or None,
                ),
                credential_updates=_build_credential_updates(command.credentials),
                provider_accounts=command.provider_accounts or None,
                provider_resources=command.provider_resources or None,
                replace_provider_accounts=bool(command.provider_accounts),
                replace_provider_resources=bool(command.provider_resources),
            )
            for oauth in command.oauth_credentials:
                platform = str(oauth.get("platform") or model.platform).strip()
                if not platform:
                    continue
                created_at = ensure_utc_datetime(oauth.get("created_at")) or datetime.now(timezone.utc)
                updated_at = ensure_utc_datetime(oauth.get("updated_at")) or created_at
                session.add(
                    AccountOAuthCredentialModel(
                        account_id=int(model.id or 0),
                        platform=platform,
                        access_token=str(oauth.get("access_token") or ""),
                        refresh_token=str(oauth.get("refresh_token") or ""),
                        expires_at=ensure_utc_datetime(oauth.get("expires_at")),
                        last_refresh_at=ensure_utc_datetime(oauth.get("last_refresh_at")),
                        created_at=created_at,
                        updated_at=updated_at,
                    )
                )
            session.commit()
            return self._load_records(session, [model])[0]

    def update(self, account_id: int, command: AccountUpdateCommand) -> AccountRecord | None:
        with Session(engine) as session:
            model = session.get(AccountModel, account_id)
            if not model:
                return None
            if command.password is not None:
                model.password = command.password
            if command.user_id is not None:
                model.user_id = command.user_id
            model.updated_at = datetime.now(timezone.utc)
            session.add(model)
            session.commit()
            session.refresh(model)
            patch_account_graph(
                session,
                model,
                lifecycle_status=command.lifecycle_status,
                validity_status=command.validity_status,
                plan=command.plan,
                primary_token=command.primary_token,
                cashier_url=command.cashier_url,
                region=command.region,
                trial_end_time=command.trial_end_time,
                summary_updates=_build_summary_updates(
                    command.overview,
                    cashier_url=command.cashier_url,
                    region=command.region,
                    trial_end_time=command.trial_end_time,
                ),
                credential_updates=_build_credential_updates(command.credentials),
                provider_accounts=command.provider_accounts,
                provider_resources=command.provider_resources,
                replace_provider_accounts=command.replace_provider_accounts,
                replace_provider_resources=command.replace_provider_resources,
            )
            session.commit()
            return self._load_records(session, [model])[0]

    def delete(self, platform: str, account_ids: list[int]) -> int:
        platform = str(platform or "").strip()
        if not platform:
            return 0
        requested_ids = [int(account_id) for account_id in account_ids if int(account_id) > 0]
        with Session(engine) as session:
            if not requested_ids:
                statement = select(AccountModel).where(AccountModel.platform == platform)
            else:
                statement = select(AccountModel).where(
                    AccountModel.platform == platform,
                    AccountModel.id.in_(requested_ids),
                )
            models = session.exec(statement).all()
            deleted = 0
            for model in models:
                account_id = model.id
                purge_account_graph(session, account_id)
                session.delete(model)
                deleted += 1
            session.commit()
            return deleted

    def import_lines(self, platform: str, lines: list[AccountImportLine]) -> int:
        created = 0
        platform = str(platform or "").strip()
        seen: set[tuple[str, str, str]] = set()
        with Session(engine) as session:
            for line in lines:
                email = str(line.email or "").strip()
                password = str(line.password or "")
                if not platform or not email:
                    continue
                identity = (platform, email, password)
                if identity in seen or self._identity_exists(session, *identity):
                    continue
                seen.add(identity)
                model = AccountModel(platform=platform, email=email, password=password)
                session.add(model)
                created += 1
            session.commit()
            models = session.exec(
                select(AccountModel)
                .where(AccountModel.platform == platform)
                .order_by(AccountModel.id.desc())
                .limit(created)
            ).all()
            by_email = {line.email: line for line in lines}
            for model in models:
                line = by_email.get(model.email)
                if not line:
                    sync_account_graph(session, model)
                    continue
                extra = dict(line.extra or {})
                summary_updates = dict(extra.get("overview") or extra.get("summary") or {})
                for key in ("trial_end_time", "cashier_url", "region", "remote_email", "checked_at"):
                    if key in extra and key not in summary_updates:
                        summary_updates[key] = extra[key]
                for key in (
                    "status",
                    "lifecycle_status",
                    "validity_status",
                    "valid",
                    "plan",
                    "plan_state",
                    "plan_name",
                    "display_status",
                    "membership_type",
                    "individual_membership_type",
                ):
                    summary_updates.pop(key, None)
                legacy_extra = {
                    key: value
                    for key, value in extra.items()
                    if key not in {
                        "overview",
                        "summary",
                        "primary_token",
                        "token",
                        "lifecycle_status",
                        "validity_status",
                        "valid",
                        "plan",
                        "status",
                        "cashier_url",
                        "trial_end_time",
                        "region",
                        "remote_email",
                        "checked_at",
                        "credentials",
                        "provider_accounts",
                        "provider_resources",
                    }
                    and value not in (None, "", [], {})
                }
                if legacy_extra:
                    summary_updates["legacy_extra"] = legacy_extra
                credential_updates = dict(extra.get("credentials") or {})
                for key in (
                    "access_token",
                    "refresh_token",
                    "session_token",
                    "id_token",
                    "accessToken",
                    "refreshToken",
                    "sessionToken",
                    "idToken",
                    "cookies",
                    "cookie",
                    "api_key",
                    "wos_session",
                    "sso",
                    "sso_rw",
                ):
                    if key in extra and key not in credential_updates:
                        credential_updates[key] = extra[key]
                primary_token = extra.get("primary_token")
                if primary_token in (None, ""):
                    primary_token = extra.get("token")
                patch_account_graph(
                    session,
                    model,
                    lifecycle_status="registered",
                    validity_status="unknown",
                    plan="unknown",
                    primary_token=str(primary_token or "") or None,
                    cashier_url=str(extra.get("cashier_url") or "") or None,
                    summary_updates=summary_updates or None,
                    credential_updates=credential_updates or None,
                    provider_accounts=list(extra.get("provider_accounts") or []) or None,
                    provider_resources=list(extra.get("provider_resources") or []) or None,
                    replace_provider_accounts=bool(extra.get("provider_accounts")),
                    replace_provider_resources=bool(extra.get("provider_resources")),
                )
            session.commit()
        return created

    def stats(self) -> AccountStats:
        with Session(engine) as session:
            accounts = session.exec(select(AccountModel).order_by(AccountModel.created_at.desc(), AccountModel.id.desc())).all()
            records = self._load_records(session, accounts)
        stats = compute_account_stats(
            [
                {
                    "lifecycle_status": item.lifecycle_status,
                    "validity_status": item.validity_status,
                    "plan": item.plan,
                }
                for item in records
            ],
            [item.platform for item in records],
        )
        return AccountStats(
            total=len(records),
            by_platform=stats["by_platform"],
            by_lifecycle_status=stats["by_lifecycle_status"],
            by_validity_status=stats["by_validity_status"],
            by_plan=stats["by_plan"],
        )

    def export_csv(self, query: AccountQuery) -> str:
        _, items = self.list(query)
        output = io.StringIO()
        writer = csv.writer(output)
        writer.writerow(
            [
                "platform",
                "email",
                "password",
                "user_id",
                "lifecycle_status",
                "validity_status",
                "plan",
                "cashier_url",
                "created_at",
            ]
        )
        for item in items:
            writer.writerow([
                item.platform,
                item.email,
                item.password,
                item.user_id,
                item.lifecycle_status,
                item.validity_status,
                item.plan,
                item.cashier_url,
                serialize_datetime(item.created_at) or "",
            ])
        return output.getvalue()
