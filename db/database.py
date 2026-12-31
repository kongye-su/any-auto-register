"""数据库模型 - SQLite via SQLModel"""
import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from sqlalchemy import Column, ForeignKey, Index, Integer, String, UniqueConstraint, event
from sqlalchemy.engine import Engine
from sqlmodel import Field, SQLModel, Session, create_engine, select


def _utcnow():
    return datetime.now(timezone.utc)


def as_utc(value: datetime) -> datetime:
    # SQLite drops the timezone on read. Stored naive values are UTC.
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


def _default_database_url() -> str:
    database_path = Path(__file__).resolve().parent.parent / "account_manager.db"
    return f"sqlite:///{database_path}"


def enable_sqlite_foreign_keys(eng: Engine) -> None:
    if eng.dialect.name != "sqlite":
        return

    @event.listens_for(eng, "connect")
    def _enable_foreign_keys(connection, _record):
        autocommit = getattr(connection, "autocommit", None)
        if autocommit is not None:
            connection.autocommit = True
        try:
            cursor = connection.cursor()
            try:
                cursor.execute("PRAGMA foreign_keys=ON")
            finally:
                cursor.close()
        finally:
            if autocommit is not None:
                connection.autocommit = autocommit


DATABASE_URL = os.getenv("ACCOUNT_MANAGER_DATABASE_URL", _default_database_url())
engine = create_engine(DATABASE_URL)
enable_sqlite_foreign_keys(engine)


class AccountModel(SQLModel, table=True):
    __tablename__ = "accounts"

    id: Optional[int] = Field(default=None, primary_key=True)
    platform: str = Field(index=True)
    email: str = Field(index=True)
    password: str
    account_type: str = Field(default="account_only", index=True)
    extra_json: str = "{}"
    created_at: datetime = Field(default_factory=_utcnow)

    def get_extra(self) -> dict:
        return json.loads(self.extra_json or "{}")

    def set_extra(self, data: dict) -> None:
        self.extra_json = json.dumps(data, ensure_ascii=False)


class AccountStateModel(SQLModel, table=True):
    __tablename__ = "account_states"

    account_id: int = Field(
        sa_column=Column(Integer, ForeignKey("accounts.id", ondelete="CASCADE"), primary_key=True)
    )
    account_status: str = Field(index=True)
    actual_email: str = ""
    checked_at: Optional[datetime] = None
    check_error: str = ""
    updated_at: datetime = Field(default_factory=_utcnow)


class AccountSubscriptionModel(SQLModel, table=True):
    __tablename__ = "account_subscriptions"

    account_id: int = Field(
        sa_column=Column(Integer, ForeignKey("accounts.id", ondelete="CASCADE"), primary_key=True)
    )
    subscription_status: str = Field(index=True)
    subscription_plan: str = Field(default="", index=True)
    expires_at: Optional[datetime] = None
    usage_json: str = "{}"
    updated_at: datetime = Field(default_factory=_utcnow)

    def get_usage(self) -> dict:
        return json.loads(self.usage_json or "{}")

    def set_usage(self, data: dict) -> None:
        self.usage_json = json.dumps(data, ensure_ascii=False)


class AccountCredentialModel(SQLModel, table=True):
    __tablename__ = "account_credentials"

    account_id: int = Field(
        sa_column=Column(Integer, ForeignKey("accounts.id", ondelete="CASCADE"), primary_key=True)
    )
    data_json: str = "{}"
    status: Optional[str] = Field(default=None, index=True)
    checked_at: Optional[datetime] = None
    check_error: str = ""
    updated_at: datetime = Field(default_factory=_utcnow)

    def get_data(self) -> dict:
        return json.loads(self.data_json or "{}")

    def set_data(self, data: dict) -> None:
        self.data_json = json.dumps(data, ensure_ascii=False)


class AccountOAuthCredentialModel(SQLModel, table=True):
    __tablename__ = "account_oauth_credentials"

    account_id: int = Field(
        sa_column=Column(Integer, ForeignKey("accounts.id", ondelete="CASCADE"), primary_key=True)
    )
    access_token: str = ""
    refresh_token: str = ""
    expires_at: Optional[datetime] = Field(default=None, index=True)
    last_refresh_at: Optional[datetime] = None
    extra_json: str = "{}"
    status: Optional[str] = Field(default=None, index=True)
    checked_at: Optional[datetime] = None
    check_error: str = ""

    def get_extra(self) -> dict:
        return json.loads(self.extra_json or "{}")

    def set_extra(self, data: dict) -> None:
        self.extra_json = json.dumps(data, ensure_ascii=False)


class AccountProviderResourceModel(SQLModel, table=True):
    __tablename__ = "account_provider_resources"

    id: Optional[int] = Field(default=None, primary_key=True)
    account_id: int = Field(
        sa_column=Column(Integer, ForeignKey("accounts.id", ondelete="CASCADE"), index=True, nullable=False)
    )
    provider_type: str = Field(index=True)
    provider_key: str = Field(index=True)
    resource_id: str = ""
    resource_value: str = ""
    credentials_json: str = "{}"

    def get_credentials(self) -> dict:
        return json.loads(self.credentials_json or "{}")

    def set_credentials(self, data: dict) -> None:
        self.credentials_json = json.dumps(data, ensure_ascii=False)


class ProviderDefinitionModel(SQLModel, table=True):
    __tablename__ = "provider_definitions"
    __table_args__ = (
        UniqueConstraint("provider_type", "provider_key", name="uq_provider_definitions_type_key"),
    )

    id: Optional[int] = Field(default=None, primary_key=True)
    provider_type: str = Field(index=True)
    provider_key: str = Field(index=True)
    label: str = ""
    description: str = ""
    driver_type: str = ""
    category: str = ""
    is_builtin: bool = False
    fields_json: str = "[]"
    metadata_json: str = "{}"
    created_at: datetime = Field(default_factory=_utcnow)
    updated_at: datetime = Field(default_factory=_utcnow)

    def get_fields(self) -> list[dict]:
        return json.loads(self.fields_json or "[]")

    def set_fields(self, data: list[dict]):
        self.fields_json = json.dumps(data or [], ensure_ascii=False)

    def get_metadata(self) -> dict:
        return json.loads(self.metadata_json or "{}")

    def set_metadata(self, data: dict):
        self.metadata_json = json.dumps(data or {}, ensure_ascii=False)


class ProviderSettingModel(SQLModel, table=True):
    __tablename__ = "provider_settings"

    definition_id: int = Field(
        sa_column=Column(Integer, ForeignKey("provider_definitions.id", ondelete="CASCADE"), primary_key=True)
    )
    display_name: str = ""
    enabled: bool = True
    is_default: bool = False
    config_json: str = "{}"
    auth_json: str = "{}"
    created_at: datetime = Field(default_factory=_utcnow)
    updated_at: datetime = Field(default_factory=_utcnow)

    def get_config(self) -> dict:
        return json.loads(self.config_json or "{}")

    def set_config(self, data: dict):
        self.config_json = json.dumps(data or {}, ensure_ascii=False)

    def get_auth(self) -> dict:
        return json.loads(self.auth_json or "{}")

    def set_auth(self, data: dict):
        self.auth_json = json.dumps(data or {}, ensure_ascii=False)


class ApiKeyModel(SQLModel, table=True):
    __tablename__ = "api_keys"
    __table_args__ = {"sqlite_autoincrement": True}

    id: Optional[int] = Field(default=None, primary_key=True)
    name: str
    key: str = Field(unique=True, index=True)
    key_preview: str = Field(index=True)
    scopes_json: str = "[]"
    ip_whitelist_json: str = "[]"
    enabled: bool = Field(default=True, index=True)
    expires_at: Optional[datetime] = Field(default=None, index=True)
    last_used_at: Optional[datetime] = Field(default=None, index=True)
    created_at: datetime = Field(default_factory=_utcnow)
    updated_at: datetime = Field(default_factory=_utcnow)

    def get_scopes(self) -> list[str]:
        return json.loads(self.scopes_json)

    def set_scopes(self, scopes: list[str]) -> None:
        self.scopes_json = json.dumps(scopes)

    def get_ip_whitelist(self) -> list[str]:
        return json.loads(self.ip_whitelist_json)

    def set_ip_whitelist(self, entries: list[str]) -> None:
        self.ip_whitelist_json = json.dumps(entries)


class ProviderSessionModel(SQLModel, table=True):
    __tablename__ = "provider_sessions"
    __table_args__ = (
        Index("ix_provider_sessions_key_status_created", "api_key_id", "status", "created_at"),
        Index("ix_provider_sessions_status_expires", "status", "expires_at"),
    )

    id: str = Field(primary_key=True)
    api_key_id: Optional[int] = Field(
        default=None, sa_column=Column(Integer, ForeignKey("api_keys.id", ondelete="SET NULL"), index=True)
    )
    provider_type: str = Field(index=True)
    provider_key: str = Field(index=True)
    external_id: str = Field(index=True)
    resource_value: str = Field(index=True)
    status: str = Field(default="active", index=True)
    context_json: str = "{}"
    result_json: str = "{}"
    expires_at: datetime = Field(index=True)
    created_at: datetime = Field(default_factory=_utcnow, index=True)
    closed_at: Optional[datetime] = None

    def get_context(self) -> dict:
        return json.loads(self.context_json)

    def set_context(self, context: dict) -> None:
        self.context_json = json.dumps(context, ensure_ascii=False)

    def get_result(self) -> dict:
        return json.loads(self.result_json)

    def set_result(self, result: dict) -> None:
        self.result_json = json.dumps(result, ensure_ascii=False)


class ApiCallLogModel(SQLModel, table=True):
    __tablename__ = "api_call_logs"
    __table_args__ = (
        Index("ix_api_call_logs_key_created", "api_key_id", "created_at"),
        Index("ix_api_call_logs_type_created", "provider_type", "created_at"),
        {"sqlite_autoincrement": True},
    )

    id: Optional[int] = Field(default=None, primary_key=True)
    request_id: str = Field(unique=True, index=True)
    api_key_id: Optional[int] = Field(
        default=None, sa_column=Column(Integer, ForeignKey("api_keys.id", ondelete="SET NULL"), index=True)
    )
    session_id: Optional[str] = Field(
        default=None, sa_column=Column(String, ForeignKey("provider_sessions.id", ondelete="SET NULL"), index=True)
    )
    method: str
    path: str = Field(index=True)
    provider_type: str = Field(default="", index=True)
    provider_key: str = Field(default="", index=True)
    action: str = Field(default="", index=True)
    status_code: int = Field(index=True)
    latency_ms: int
    client_ip: str = ""
    error: str = ""
    request_summary_json: str = "{}"
    response_summary_json: str = "{}"
    created_at: datetime = Field(default_factory=_utcnow, index=True)


class TaskLog(SQLModel, table=True):
    __tablename__ = "task_logs"

    id: Optional[int] = Field(default=None, primary_key=True)
    platform: str
    email: str
    status: str        # success | failed
    error: str = ""
    detail_json: str = "{}"
    created_at: datetime = Field(default_factory=_utcnow)


class TaskModel(SQLModel, table=True):
    __tablename__ = "tasks"

    id: str = Field(primary_key=True)
    type: str = Field(index=True)
    platform: str = Field(default="", index=True)
    status: str = Field(default="pending", index=True)
    payload_json: str = "{}"
    result_json: str = "{}"
    progress_current: int = 0
    progress_total: int = 0
    success_count: int = 0
    error_count: int = 0
    error: str = ""
    started_at: Optional[datetime] = None
    finished_at: Optional[datetime] = None
    created_at: datetime = Field(default_factory=_utcnow)
    updated_at: datetime = Field(default_factory=_utcnow)

    def get_payload(self) -> dict:
        return json.loads(self.payload_json or "{}")

    def set_payload(self, data: dict):
        self.payload_json = json.dumps(data or {}, ensure_ascii=False)

    def get_result(self) -> dict:
        return json.loads(self.result_json or "{}")

    def set_result(self, data: dict):
        self.result_json = json.dumps(data or {}, ensure_ascii=False)


class TaskEventModel(SQLModel, table=True):
    __tablename__ = "task_events"

    id: Optional[int] = Field(default=None, primary_key=True)
    task_id: str = Field(index=True)
    type: str = Field(default="log", index=True)
    level: str = "info"
    message: str = ""
    detail_json: str = "{}"
    created_at: datetime = Field(default_factory=_utcnow)

    def get_detail(self) -> dict:
        return json.loads(self.detail_json or "{}")

    def set_detail(self, data: dict):
        self.detail_json = json.dumps(data or {}, ensure_ascii=False)


class ProxyModel(SQLModel, table=True):
    __tablename__ = "proxies"

    id: Optional[int] = Field(default=None, primary_key=True)
    url: str = Field(unique=True)
    success_count: int = 0
    fail_count: int = 0
    is_active: bool = True
    last_checked: Optional[datetime] = None


def save_account(account) -> AccountModel:
    """从平台账号写入数据库，同平台同邮箱时更新现有记录。"""
    with Session(engine, expire_on_commit=False) as session:
        model = session.exec(
            select(AccountModel)
            .where(AccountModel.platform == account.platform)
            .where(AccountModel.email == account.email)
        ).first()
        if model is None:
            model = AccountModel(platform=account.platform, email=account.email, password=account.password)
        extra = dict(getattr(account, "extra", {}) or {})
        account_overview = dict(extra.pop("account_overview", {}) or {})
        account_type = "account_only"
        model_extra = {key: extra.pop(key) for key in ("user_id", "region", "organization_id", "workspace_id", "workspace_slug", "oauth_provider", "project_group_id", "account_id", "org_id") if extra.get(key) not in (None, "")}
        if getattr(account, "user_id", "") and "user_id" not in model_extra:
            model_extra["user_id"] = account.user_id
        if getattr(account, "region", "") and "region" not in model_extra:
            model_extra["region"] = account.region
        oauth_keys = {"access_token", "refresh_token", "id_token", "client_id", "client_secret", "firebase_refresh_token"}
        oauth_data = {key: extra.pop(key) for key in list(extra) if key in oauth_keys}
        credential_keys = {"sso", "sso_rw", "session_token", "cookies", "cookie", "session_cookie", "wos_session", "token", "api_key", "auth_token"}
        credential_data = {key: extra.pop(key) for key in list(extra) if key in credential_keys}
        provider_resources = list(extra.pop("provider_resources", []) or [])
        subscription_data = dict(extra.pop("subscription", {}) or {})
        extra.pop("cashier_url", None)
        extra.pop("primary_token", None)
        extra.pop("provider_accounts", None)
        model.set_extra({**model.get_extra(), **extra, **model_extra})
        model.password = account.password
        session.add(model)
        session.flush()
        account_status = account_overview.get("account_status")
        status_value = getattr(getattr(account, "status", None), "value", getattr(account, "status", None))
        if account_status in {"valid", "invalid", "banned", "locked"} or status_value in {"invalid", "banned", "locked"}:
            state = session.get(AccountStateModel, model.id) or AccountStateModel(account_id=model.id, account_status="valid")
            if account_status in {"valid", "invalid", "banned", "locked"}:
                state.account_status = account_status
            elif status_value in {"invalid", "banned", "locked"}:
                state.account_status = status_value
            state.actual_email = str(account_overview.get("actual_email") or "") if account_overview.get("actual_email") != model.email else ""
            state.checked_at = account_overview.get("checked_at") or state.checked_at
            state.check_error = str(account_overview.get("check_error") or "")
            session.add(state)
        plan_state = str(account_overview.get("plan_state") or "").lower()
        if plan_state in {"free", "trial", "subscribed", "expired"}:
            subscription_data.setdefault("subscription_status", plan_state)
        plan = account_overview.get("plan") or account_overview.get("plan_name")
        if plan:
            subscription_data.setdefault("subscription_plan", str(plan))
        if account.trial_end_time:
            subscription_data.setdefault("expires_at", datetime.fromtimestamp(account.trial_end_time, timezone.utc))
        usage_fields = {"chatgpt_usage", "remaining_credits", "usage_total", "plan_credits", "days_until_reset", "next_reset_at", "usage_models", "usage_breakdowns", "quota_note"}
        usage = {key: account_overview[key] for key in usage_fields if key in account_overview}
        usage.update({key: subscription_data["usage"][key] for key in usage_fields if key in dict(subscription_data.get("usage") or {})})
        subscription_data.update({key: account_overview[key] for key in ("subscription_status", "subscription_plan", "expires_at") if key in account_overview})
        if subscription_data:
            sub = session.get(AccountSubscriptionModel, model.id) or AccountSubscriptionModel(account_id=model.id, subscription_status="free")
            status = subscription_data.get("subscription_status")
            if status in {"free", "trial", "subscribed", "expired"}:
                sub.subscription_status = status
            sub.subscription_plan = str(subscription_data.get("subscription_plan") or sub.subscription_plan or "")
            expiry = subscription_data.get("expires_at")
            sub.expires_at = datetime.fromtimestamp(expiry, timezone.utc) if isinstance(expiry, (int, float)) else expiry
            sub.set_usage({**sub.get_usage(), **usage})
            session.add(sub)
        if oauth_data:
            oauth = session.get(AccountOAuthCredentialModel, model.id) or AccountOAuthCredentialModel(account_id=model.id)
            oauth.access_token = str(oauth_data.pop("access_token", "") or "")
            oauth.refresh_token = str(oauth_data.pop("refresh_token", "") or "")
            oauth.set_extra(oauth_data)
            session.add(oauth)
            account_type = "with_credentials"
        if credential_data:
            credentials = session.get(AccountCredentialModel, model.id) or AccountCredentialModel(account_id=model.id)
            credentials.set_data({**credentials.get_data(), **credential_data})
            session.add(credentials)
            account_type = "with_credentials"
        for item in provider_resources:
            if not isinstance(item, dict) or not item.get("provider_type") or not item.get("provider_key"):
                continue
            row = AccountProviderResourceModel(account_id=model.id, provider_type=item["provider_type"], provider_key=item["provider_key"], resource_id=str(item.get("resource_id") or ""), resource_value=str(item.get("resource_value") or ""))
            row.set_credentials(dict(item.get("credentials") or {}))
            session.add(row)
        if oauth_data or credential_data:
            account_type = "with_credentials"
        model.account_type = account_type
        session.commit()
        return model


def init_db():
    SQLModel.metadata.create_all(engine)


def get_session():
    with Session(engine) as session:
        yield session
