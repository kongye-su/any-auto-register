"""Contracts shared by platform plugins and the application runtime."""
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable, Protocol


class PlatformEnvProtocol(Protocol):
    log_fn: Callable[[str], None]
    proxy_pool: Any
    proxy: str | None
    extra: dict[str, Any]
    executor_type: str

    def log(self, message: str) -> None: ...

    def get_config(self, key: str, default: str = "") -> str: ...

    def get_config_all(self) -> dict[str, str]: ...

    def set_config(self, key: str, value: str) -> None: ...

    def get_captcha(self, provider_key: str | None = None) -> Any: ...

    def solve_turnstile(self, page_url: str, site_key: str) -> str: ...

    def get_executor(self) -> Any: ...


@dataclass(slots=True)
class CheckResult:
    valid: bool
    overview: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class ActionResult:
    ok: bool
    data: Any = None
    error: str = ""
    credentials: dict[str, Any] = field(default_factory=dict)
    oauth_tokens: dict[str, Any] = field(default_factory=dict)
    plan: str = ""
    overview: dict[str, Any] | None = None


@dataclass(slots=True)
class ActionSpec:
    id: str
    label: str
    handler: Callable[..., ActionResult]
    params: list[dict[str, Any]] = field(default_factory=list)
    sync: bool = False
    aliases: tuple[str, ...] = ()


def _utcnow_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def build_account_overview(platform: str, data: dict[str, Any]) -> dict[str, Any] | None:
    if not isinstance(data, dict):
        return None

    overview: dict[str, Any] = {
        "platform": platform,
        "checked_at": _utcnow_iso(),
        "chips": [],
    }
    if "valid" in data:
        overview["valid"] = bool(data.get("valid"))
        overview["chips"].append("有效" if data.get("valid") else "失效")

    actual_email = ""
    if isinstance(data.get("remote_user"), dict):
        actual_email = str(data["remote_user"].get("email", "") or "")
    elif isinstance(data.get("portal_user"), dict):
        actual_email = str(data["portal_user"].get("email", "") or "")
    if actual_email:
        overview["actual_email"] = actual_email

    if "trial_eligible" in data:
        overview["trial_eligible"] = data.get("trial_eligible")
        overview["chips"].append("可试用" if data.get("trial_eligible") else "不可试用")
    if data.get("trial_length_days"):
        overview["trial_length_days"] = data.get("trial_length_days")
        overview["chips"].append(f"{data['trial_length_days']}天试用")
    if "has_valid_payment_method" in data:
        overview["has_valid_payment_method"] = data.get("has_valid_payment_method")
        overview["chips"].append("已绑卡" if data.get("has_valid_payment_method") else "未绑卡")

    for key in (
        "remaining_credits",
        "usage_total",
        "plan_credits",
        "next_reset_at",
        "days_until_reset",
        "prompt_credits_limit",
        "flow_action_credits_limit",
        "prompt_remaining_percent",
        "flow_action_remaining_percent",
    ):
        if data.get(key) not in (None, ""):
            overview[key] = data.get(key)
    if isinstance(data.get("usage_breakdowns"), list):
        overview["usage_breakdowns"] = data.get("usage_breakdowns")
        for item in data.get("usage_breakdowns") or []:
            if not isinstance(item, dict):
                continue
            label = item.get("display_name") or item.get("resource_type") or "usage"
            remaining = item.get("remaining_usage")
            limit = item.get("usage_limit")
            chip = f"{label}"
            if remaining not in (None, ""):
                chip += f" 剩{remaining}"
            if limit not in (None, ""):
                chip += f" / {limit}"
            overview["chips"].append(chip)

    if data.get("quota_note"):
        overview["quota_note"] = data.get("quota_note")

    overview["chips"] = [chip for chip in overview["chips"] if chip]
    return overview if len(overview) > 2 else None
