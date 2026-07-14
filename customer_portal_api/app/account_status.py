from __future__ import annotations

import json


PORTAL_ACCOUNT_OVERVIEW_STATUS_KEYS = {
    "status",
    "lifecycle_status",
    "validity_status",
    "plan",
    "plan_state",
    "plan_name",
    "display_status",
    "membership_type",
    "individual_membership_type",
}


def sanitize_account_overview(
    value: object,
    *,
    lifecycle_status: str,
    validity_status: str,
    plan: str,
) -> dict:
    if isinstance(value, dict):
        overview = dict(value)
    else:
        try:
            parsed = json.loads(str(value or "{}"))
        except (TypeError, ValueError, json.JSONDecodeError):
            parsed = {}
        overview = dict(parsed) if isinstance(parsed, dict) else {}
    for key in PORTAL_ACCOUNT_OVERVIEW_STATUS_KEYS:
        overview.pop(key, None)
    overview.update(
        {
            "lifecycle_status": lifecycle_status,
            "validity_status": validity_status,
            "plan": plan,
        }
    )
    if validity_status == "valid":
        overview["valid"] = True
    elif validity_status == "invalid":
        overview["valid"] = False
    else:
        overview.pop("valid", None)
    return overview
