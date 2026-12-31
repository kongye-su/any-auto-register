import json
import re
from datetime import datetime, timedelta, timezone

from db.api_call_logs_repository import ApiCallLogsRepository
from db.database import ApiCallLogModel, as_utc
from db.provider_sessions_repository import ProviderSessionsRepository

_logs = ApiCallLogsRepository()
_sessions = ProviderSessionsRepository()
_KEY_TOKEN = re.compile(r"sk-[a-z0-9_-]+", re.IGNORECASE | re.ASCII)
_SENSITIVE_FIELDS = {
    "imageb64", "images", "apikey", "authorization", "contextjson", "auth", "password", "token",
    "config", "proxyurl",
}


def _redact(value):
    if isinstance(value, dict):
        return {
            _redact(name): _redact(entry) for name, entry in value.items()
            if not _KEY_TOKEN.search(name)
            and re.sub(r"[^a-z0-9]", "", name.lower()).removeprefix("x") not in _SENSITIVE_FIELDS
        }
    if isinstance(value, (list, tuple)):
        return [_redact(entry) for entry in value]
    if isinstance(value, str):
        return _KEY_TOKEN.sub("[REDACTED]", value)
    return value


def write_log(
    *, request_id: str, method: str, path: str, status_code: int, latency_ms: int,
    api_key_id: int | None = None, session_id: str | None = None, provider_type: str = "",
    provider_key: str = "", action: str = "", client_ip: str = "", error: str = "",
    request_summary: dict | None = None, response_summary: dict | None = None,
) -> None:
    _logs.create(ApiCallLogModel(
        request_id=request_id, api_key_id=api_key_id, session_id=session_id,
        method=_redact(method), path=_redact(path), provider_type=_redact(provider_type),
        provider_key=_redact(provider_key), action=_redact(action), client_ip=_redact(client_ip),
        status_code=status_code, latency_ms=latency_ms, error=_redact(error),
        request_summary_json=json.dumps(_redact(request_summary or {}), ensure_ascii=False),
        response_summary_json=json.dumps(_redact(response_summary or {}), ensure_ascii=False),
    ))


def _since(days: int | None) -> datetime | None:
    if days is None:
        return None
    if days < 0:
        raise ValueError("days must be non-negative")
    try:
        return datetime.now(timezone.utc) - timedelta(days=days)
    except OverflowError:
        raise ValueError("days is out of range") from None


def get_stats(days: int | None = None, api_key_id: int | None = None) -> dict:
    total, successes, avg_latency_ms = _logs.stats(since=_since(days), api_key_id=api_key_id)
    return {
        "total_calls": total, "success_calls": successes,
        "success_rate": round(100 * successes / total, 1) if total else 0.0,
        "avg_latency_ms": avg_latency_ms, "active_sessions": _sessions.count_active(api_key_id=api_key_id),
    }


def list_logs(
    *, api_key_id: int | None = None, provider_type: str | None = None,
    status_group: str | None = None, status_code: int | None = None,
    request_id: str | None = None, session_id: str | None = None,
    days: int | None = None, page: int = 1, page_size: int = 50,
) -> dict:
    rows, total = _logs.list(
        api_key_id=api_key_id, provider_type=provider_type, status_group=status_group,
        status_code=status_code, request_id=request_id, session_id=session_id,
        since=_since(days), page=page, page_size=page_size,
    )
    items = []
    for log, name in rows:
        item = log.model_dump(exclude={"request_summary_json", "response_summary_json"})
        items.append(dict(
            item, api_key_name=name, created_at=as_utc(log.created_at),
            request_summary=json.loads(log.request_summary_json),
            response_summary=json.loads(log.response_summary_json),
        ))
    return {"items": items, "total": total, "page": page, "page_size": page_size}


def prune_logs(before_days: int) -> dict:
    if before_days < 0:
        raise ValueError("before_days must be non-negative")
    try:
        return {"ok": True, "deleted": _logs.prune(before_days)}
    except OverflowError:
        raise ValueError("before_days is out of range") from None


def list_sessions(
    *, provider_type: str | None = None, status: str | None = None,
    api_key_id: int | None = None, page: int = 1, page_size: int = 50,
) -> dict:
    rows, total = _sessions.list(
        provider_type=provider_type, status=status, api_key_id=api_key_id, page=page, page_size=page_size,
    )
    items = []
    for session, name in rows:
        item = session.model_dump(exclude={"context_json", "result_json"})
        for field in ("created_at", "expires_at", "closed_at"):
            if item[field] is not None:
                item[field] = as_utc(item[field])
        items.append(dict(item, api_key_name=name, result=session.get_result()))
    return {"items": items, "total": total, "page": page, "page_size": page_size}
