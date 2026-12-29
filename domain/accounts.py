from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional


@dataclass(slots=True)
class AccountRecord:
    id: int
    platform: str
    email: str
    password: str
    account_type: str = "account_only"
    extra: dict = field(default_factory=dict)
    created_at: Optional[datetime] = None
    state: dict | None = None
    subscription: dict | None = None
    credentials: dict | None = None
    oauth: dict | None = None
    provider_resources: list[dict] = field(default_factory=list)
    display_summary: dict = field(default_factory=dict)


@dataclass(slots=True)
class AccountQuery:
    platform: str = ""
    account_type: str = ""
    account_status: str = ""
    subscription_status: str = ""
    subscription_plan: str = ""
    credential_status: str = ""
    oauth_status: str = ""
    email: str = ""
    created_after: str = ""
    created_before: str = ""
    sort_by: str = "created_at"
    sort_order: str = "desc"
    page: int = 1
    page_size: int = 20


@dataclass(slots=True)
class AccountCreateCommand:
    platform: str
    email: str
    password: str
    account_type: str = "account_only"
    extra: dict = field(default_factory=dict)
    state: dict | None = None
    subscription: dict | None = None
    credentials: dict | None = None
    oauth: dict | None = None
    provider_resources: list[dict] = field(default_factory=list)


@dataclass(slots=True)
class AccountUpdateCommand:
    password: Optional[str] = None
    account_type: Optional[str] = None
    extra: Optional[dict] = None
    state: Optional[dict] = None
    subscription: Optional[dict] = None
    credentials: Optional[dict] = None
    oauth: Optional[dict] = None
    provider_resources: Optional[list[dict]] = None


@dataclass(slots=True)
class AccountImportLine:
    email: str
    password: str
    extra: dict = field(default_factory=dict)


@dataclass(slots=True)
class AccountStats:
    total: int
    by_platform: dict[str, int]
    by_account_type: dict[str, int] = field(default_factory=dict)
    by_account_status: dict[str, int] = field(default_factory=dict)
    by_subscription_status: dict[str, int] = field(default_factory=dict)
    by_subscription_plan: dict[str, int] = field(default_factory=dict)
    by_credential_status: dict[str, int] = field(default_factory=dict)
    by_oauth_status: dict[str, int] = field(default_factory=dict)


@dataclass(slots=True)
class AccountExportSelection:
    platform: str = ""
    ids: list[int] = field(default_factory=list)
    select_all: bool = False
    account_type: str = ""
    account_status: str = ""
    subscription_status: str = ""
    subscription_plan: str = ""
    credential_status: str = ""
    oauth_status: str = ""
    email: str = ""


@dataclass(slots=True)
class AccountDeleteCommand:
    platform: str
    ids: list[int] = field(default_factory=list)
