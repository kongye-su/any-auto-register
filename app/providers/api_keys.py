import hmac
import ipaddress
import json
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from threading import Lock
from time import monotonic

from db.api_call_logs_repository import ApiCallLogsRepository
from db.api_keys_repository import ApiKeysRepository
from db.database import ApiKeyModel, as_utc
from db.provider_settings_repository import ProviderSettingsRepository

PROVIDER_TYPES = frozenset({"mailbox", "sms", "captcha", "proxy", "vision"})
SCOPES = PROVIDER_TYPES | {"*"}

_last_touched: dict[int, float] = {}
_touch_lock = Lock()
_keys = ApiKeysRepository()
_logs = ApiCallLogsRepository()


@dataclass(frozen=True)
class AuthenticationResult:
    api_key_id: int | None = None
    scopes: tuple[str, ...] = ()
    error_code: str | None = None


def authenticate(credential: str, client_ip: str, required_scope: str | None = None) -> AuthenticationResult:
    key = _keys.get_by_key(credential)
    if key is None or not hmac.compare_digest(key.key.encode(), credential.encode()):
        return AuthenticationResult(error_code="INVALID_API_KEY")
    if not key.enabled:
        return AuthenticationResult(key.id, error_code="API_KEY_DISABLED")
    if key.expires_at is not None and as_utc(key.expires_at) <= datetime.now(timezone.utc):
        return AuthenticationResult(key.id, error_code="API_KEY_EXPIRED")
    whitelist = key.get_ip_whitelist()
    if whitelist:
        try:
            address = ipaddress.ip_address(client_ip)
            allowed = any(address in ipaddress.ip_network(entry, strict=False) for entry in whitelist)
        except ValueError:
            allowed = False
        if not allowed:
            return AuthenticationResult(key.id, error_code="IP_RESTRICTED")
    scopes = tuple(key.get_scopes())
    if required_scope is not None and "*" not in scopes and required_scope not in scopes:
        return AuthenticationResult(key.id, error_code="SCOPE_FORBIDDEN")
    return AuthenticationResult(key.id, scopes)


def touch_last_used(api_key_id: int) -> None:
    with _touch_lock:
        now = monotonic()
        last = _last_touched.get(api_key_id)
        if last is not None and now - last < 30:
            return
        _last_touched[api_key_id] = now
    try:
        _keys.touch(api_key_id, datetime.now(timezone.utc))
    except Exception:
        pass


def _key_values(payload: dict) -> dict:
    values = {key: payload[key] for key in ("name", "enabled", "expires_at") if key in payload}
    if "name" in values:
        if not values["name"] or not values["name"].strip():
            raise ValueError("name must not be blank")
        values["name"] = values["name"].strip()
    if "enabled" in values and values["enabled"] is None:
        raise ValueError("enabled must be a boolean")
    if "scopes" in payload:
        scopes = payload["scopes"]
        if not scopes or not SCOPES.issuperset(scopes):
            raise ValueError("scopes must contain only supported scopes and cannot be empty")
        values["scopes_json"] = json.dumps(scopes)
    if "ip_whitelist" in payload:
        entries = payload["ip_whitelist"]
        if entries is None:
            raise ValueError("ip_whitelist must be a list of IP addresses or CIDRs")
        try:
            for entry in entries:
                if not isinstance(entry, str):
                    raise ValueError
                ipaddress.ip_network(entry, strict=False)
        except ValueError:
            raise ValueError("ip_whitelist must contain valid IP addresses or CIDRs") from None
        values["ip_whitelist_json"] = json.dumps(entries)
    if "expires_in_days" in payload:
        days = payload["expires_in_days"]
        if days is None or days <= 0 or "expires_at" in payload:
            raise ValueError("supply either expires_at or a positive expires_in_days")
        try:
            values["expires_at"] = datetime.now(timezone.utc) + timedelta(days=days)
        except OverflowError:
            raise ValueError("expires_in_days is out of range") from None
    elif values.get("expires_at") is not None:
        try:
            values["expires_at"] = as_utc(values["expires_at"])
        except OverflowError:
            raise ValueError("expires_at is out of range") from None
    return values


def _serialize(key: ApiKeyModel, counts: tuple[int, int] = (0, 0)) -> dict:
    item = key.model_dump(exclude={"key", "scopes_json", "ip_whitelist_json"})
    for field in ("created_at", "updated_at", "expires_at", "last_used_at"):
        if item[field] is not None:
            item[field] = as_utc(item[field])
    return dict(
        item, api_key=key.key, scopes=key.get_scopes(), ip_whitelist=key.get_ip_whitelist(),
        today_calls=counts[0], total_calls=counts[1],
    )


def list_keys(*, search: str | None = None, status: str | None = None, scope: str | None = None) -> dict:
    keys = _keys.list(search=search, status=status, scope=scope)
    counts = _logs.counts_by_key([key.id for key in keys])
    return {"items": [_serialize(key, counts.get(key.id, (0, 0))) for key in keys], "total": len(keys)}


def create_key(**payload) -> dict:
    values = _key_values(payload)
    key = f"sk-{secrets.token_urlsafe(32)}"
    return _serialize(_keys.create(ApiKeyModel(key=key, key_preview=f"{key[:7]}...{key[-4:]}", **values)))


def update_key(key_id: int, **payload) -> dict | None:
    key = _keys.update(key_id, _key_values(payload))
    return _serialize(key, _logs.counts_by_key([key_id]).get(key_id, (0, 0))) if key is not None else None


def delete_key(key_id: int) -> bool:
    if not _keys.delete(key_id):
        return False
    with _touch_lock:
        _last_touched.pop(key_id, None)
    return True


def discover_providers(scopes, provider_type: str | None = None) -> list[dict]:
    allowed = PROVIDER_TYPES if "*" in scopes else PROVIDER_TYPES.intersection(scopes)
    if provider_type is not None:
        allowed = allowed.intersection({provider_type})
    settings = ProviderSettingsRepository()
    return [
        {
            "provider_type": definition.provider_type,
            "provider_key": definition.provider_key,
            "label": item.display_name or definition.label or definition.provider_key,
            "description": definition.description,
            "is_default": item.is_default,
        }
        for domain in sorted(allowed)
        for item, definition in settings.list_enabled(domain)
    ]
