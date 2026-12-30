"""Data records shared across the application and infrastructure layers."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
import time
from typing import Any, Optional


class AccountStatus(str, Enum):
    REGISTERED   = "registered"
    TRIAL        = "trial"
    SUBSCRIBED   = "subscribed"
    EXPIRED      = "expired"
    INVALID      = "invalid"


@dataclass
class Account:
    platform: str
    email: str
    password: str
    user_id: str = ""
    region: str = ""
    token: str = ""
    status: AccountStatus = AccountStatus.REGISTERED
    trial_end_time: int = 0       # unix timestamp
    extra: dict = field(default_factory=dict)  # 平台自定义字段
    created_at: int = field(default_factory=lambda: int(time.time()))


@dataclass(slots=True, frozen=True)
class RefreshedTokens:
    access_token: str
    refresh_token: str = ""
    session_token: str = ""
    id_token: str = ""
    expires_at: datetime | None = None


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
class ActionParameter:
    key: str
    label: str
    type: str
    options: list[str] = field(default_factory=list)


@dataclass(slots=True)
class PlatformAction:
    id: str
    label: str
    params: list[ActionParameter] = field(default_factory=list)
    sync: bool = False


@dataclass(slots=True)
class ActionExecutionResult:
    ok: bool
    data: Any = None
    error: str = ""


@dataclass(slots=True)
class PlatformCapabilities:
    supported_executors: list[str] = field(default_factory=list)
    supported_identity_modes: list[str] = field(default_factory=list)
    supported_oauth_providers: list[str] = field(default_factory=list)


@dataclass(slots=True)
class PlatformDescriptor:
    name: str
    display_name: str
    version: str
    allowed_plans: list[str]
    capabilities: PlatformCapabilities


@dataclass(slots=True)
class ProxyRecord:
    id: int
    url: str
    success_count: int = 0
    fail_count: int = 0
    is_active: bool = True
    last_checked: Optional[datetime] = None


@dataclass(slots=True)
class ProxyCheckSummary:
    ok: int = 0
    fail: int = 0


@dataclass(slots=True)
class TaskLogRecord:
    id: int
    platform: str
    email: str
    status: str
    error: str = ""
    detail: dict | None = None
    created_at: Optional[datetime] = None


TASK_TYPE_REGISTER = "register"
TASK_TYPE_ACCOUNT_CHECK = "account_check"
TASK_TYPE_PLATFORM_ACTION = "platform_action"
TASK_TYPE_OAUTH = "oauth"

TASK_STATUS_PENDING = "pending"
TASK_STATUS_CLAIMED = "claimed"
TASK_STATUS_RUNNING = "running"
TASK_STATUS_SUCCEEDED = "succeeded"
TASK_STATUS_FAILED = "failed"
TASK_STATUS_INTERRUPTED = "interrupted"
TASK_STATUS_CANCEL_REQUESTED = "cancel_requested"
TASK_STATUS_CANCELLED = "cancelled"

TERMINAL_TASK_STATUSES = {
    TASK_STATUS_SUCCEEDED,
    TASK_STATUS_FAILED,
    TASK_STATUS_INTERRUPTED,
    TASK_STATUS_CANCELLED,
}
ACTIVE_TASK_STATUSES = {
    TASK_STATUS_CLAIMED,
    TASK_STATUS_RUNNING,
    TASK_STATUS_CANCEL_REQUESTED,
}


@dataclass(slots=True)
class TaskProgress:
    current: int = 0
    total: int = 0


@dataclass(slots=True)
class TaskSummary:
    id: str
    type: str
    platform: str
    status: str
    progress: TaskProgress
    success: int = 0
    error_count: int = 0
    error: str = ""
    created_at: Optional[datetime] = None
    started_at: Optional[datetime] = None
    finished_at: Optional[datetime] = None
    result: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class TaskEvent:
    id: int
    task_id: str
    type: str
    level: str
    message: str
    line: str
    detail: dict[str, Any] = field(default_factory=dict)
    created_at: Optional[datetime] = None
