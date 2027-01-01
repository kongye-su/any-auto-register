"""Shared provider service layer used by /v1/* and /api/provider-workbench/*."""
from __future__ import annotations

import secrets
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from threading import Lock

from app.providers import provider_factory
from db.database import AccountModel, AccountProviderResourceModel, ProviderSessionModel, as_utc, engine
from db.provider_sessions_repository import ProviderSessionsRepository
from db.provider_settings_repository import ProviderSettingsRepository
from db.proxies_repository import ProxiesRepository
from providers.mailbox.base import MailboxAccount, MailboxContextError, MailboxMessageNotFoundError
from core.mailbox_context import mailbox_context, normalize_mailbox_extra
from sqlalchemy import func
from sqlmodel import Session, select


class ProviderError(Exception):
    pass


class ProviderBadRequestError(ProviderError):
    pass


class ProviderHandleNotFoundError(ProviderError):
    pass


class ProviderMessageNotFoundError(ProviderHandleNotFoundError):
    pass


class ProviderUnsupportedError(ProviderError):
    pass


class ProviderUpstreamError(ProviderError):
    pass


class ProviderUnavailableError(ProviderError):
    pass


class ProviderTimeoutError(ProviderError):
    pass


_sessions = ProviderSessionsRepository()
_settings = ProviderSettingsRepository()
_cache: dict[str, tuple[object, datetime]] = {}
_lock = Lock()


def _mailbox_account(email: str, external_id: str, extra: dict | None = None) -> MailboxAccount:
    return MailboxAccount(email=email, external_id=external_id or "", extra=normalize_mailbox_extra(extra))


def _persist_mailbox_context(handle: str, account: MailboxAccount, before_ids: set | list) -> None:
    _sessions.update(handle, context={"extra": mailbox_context(account.extra), "before_ids": list(before_ids)})


def _ensure_mailbox_read_auth(mailbox, account: MailboxAccount, persist=None) -> None:
    ensure = getattr(mailbox, "ensure_read_session", None)
    if ensure is None:
        ensure = getattr(mailbox, "ensure_read_auth", None)
    if ensure is not None:
        ensure(account)
        if persist is not None:
            persist()

_MAILBOX_DIRECT_FIELDS: dict[str, tuple[str, ...]] = {
    "cfworker_admin_api": ("email",), "freemail_api": ("email",), "aitre_api": ("email",),
    "outlook_email_api": ("email",), "ddg_email": ("email",), "moemail_api": ("external_id",),
    "laoudo_api": ("external_id",), "duckmail_api": ("external_id",),
    "tempmail_lol_api": ("external_id",), "tempmail_web_api": ("external_id",),
    "testmail_api": ("external_id",), "instant_mail_api": ("email", "external_id"),
    "generic_http_mailbox": ("email", "external_id"),
}
_MAILBOX_EXTERNAL_ID_LABELS = {
    "moemail_api": "邮箱 ID", "laoudo_api": "accountId", "duckmail_api": "Bearer Token",
    "tempmail_lol_api": "Inbox Token", "tempmail_web_api": "JWT Token", "testmail_api": "Tag",
    "instant_mail_api": "HD 邮箱 ID / temp-mail Token（temp-mail.io 可留空）",
}

def _mailbox_direct_fields(driver_type: str) -> tuple[str, ...]:
    return _MAILBOX_DIRECT_FIELDS.get(driver_type, ("email", "external_id"))

def list_workbench_providers() -> dict[str, list[dict]]:
    result: dict[str, list[dict]] = {"mailbox": [], "sms": []}
    for kind in ("mailbox", "sms"):
        for item, definition in _settings.list_enabled(kind):
            entry = {"provider_type": definition.provider_type, "provider_key": definition.provider_key,
                     "driver_type": definition.driver_type, "label": item.display_name or definition.label or definition.provider_key,
                     "description": definition.description, "is_default": item.is_default}
            fields = _mailbox_direct_fields(definition.driver_type) if kind == "mailbox" else ("external_id",)
            entry["direct_fields"] = list(fields)
            if kind == "mailbox" and "external_id" in fields and definition.driver_type in _MAILBOX_EXTERNAL_ID_LABELS:
                entry["external_id_label"] = _MAILBOX_EXTERNAL_ID_LABELS[definition.driver_type]
            result[kind].append(entry)
    return result


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _clean_key(provider_key: str | None) -> str:
    return str(provider_key or "").strip()


def _enabled(kind: str, key: str):
    for setting, definition in _settings.list_enabled(kind):
        if definition.provider_key == key:
            return definition, setting
    raise ProviderUnavailableError(f"No enabled {kind} provider is available")


def _new_id(prefix: str) -> str:
    return f"{prefix}_{secrets.token_hex(12)}"


def _validate_timeout(timeout: object, *, maximum: int = 180) -> int:
    if not isinstance(timeout, int) or isinstance(timeout, bool) or not 1 <= timeout <= maximum:
        raise ProviderBadRequestError(f"timeout must be between 1 and {maximum} seconds")
    return timeout


def _load(handle: str, api_key_id: int | None, kind: str, enforce_owner: bool = True):
    row = _sessions.get(handle)
    if (
        row is None
        or row.provider_type != kind
        or (enforce_owner and row.api_key_id != api_key_id)
        or row.status != "active"
    ):
        raise ProviderHandleNotFoundError("Provider handle not found")

    expires = as_utc(row.expires_at)
    if expires <= _now():
        _sessions.update(handle, status="expired", closed_at=_now())
        with _lock:
            _cache.pop(handle, None)
        raise ProviderHandleNotFoundError("Provider handle not found")

    with _lock:
        cached = _cache.get(handle)
    if cached is not None:
        return row, cached[0]

    account = None
    before_ids = set()
    try:
        if kind == "mailbox":
            provider = provider_factory.create_saved_mailbox(row.provider_key)
            context = row.get_context()
            account = _mailbox_account(
                email=row.resource_value,
                external_id=row.external_id,
                extra=context.get("extra") or {},
            )
            value: object = (provider, account, set(context.get("before_ids") or []))
        else:
            definition, setting = _enabled("sms", row.provider_key)
            value = provider_factory.create_configured_provider(
                definition, {**setting.get_config(), **setting.get_auth()},
            )
    except Exception as exc:
        raise ProviderUpstreamError("Provider session could not be restored") from exc

    with _lock:
        _cache[handle] = (value, expires)
    return row, value


def _save_mailbox_session(mailbox, account: MailboxAccount, key: str, api_key_id: int | None, before_ids: list) -> dict:
    handle = _new_id("mbx")
    expires = _now() + timedelta(minutes=30)
    row = ProviderSessionModel(
        id=handle,
        api_key_id=api_key_id,
        provider_type="mailbox",
        provider_key=key,
        external_id=account.external_id or "",
        resource_value=account.email,
        expires_at=expires,
    )
    row.set_context({"extra": mailbox_context(account.extra), "before_ids": before_ids})
    _sessions.create(row)
    with _lock:
        _cache[handle] = ((mailbox, account, set(before_ids)), expires)
    return {
        "mailbox_id": handle,
        "external_id": row.external_id,
        "email": row.resource_value,
        "provider_key": key,
        "expires_at": expires,
    }


def allocate_mailbox(api_key_id: int | None = None, provider_key: str | None = None) -> dict:
    requested_key = _clean_key(provider_key)
    try:
        if requested_key:
            _enabled("mailbox", requested_key)
            mailbox = provider_factory.create_saved_mailbox(requested_key)
        else:
            if not _settings.list_enabled("mailbox"):
                raise ProviderUnavailableError("No enabled mailbox provider is available")
            mailbox = provider_factory.create_mailbox("")

        account = mailbox.acquire_mailbox()
        resolved_key = str(
            (account.extra or {}).get("mailbox_provider_key")
            or requested_key
            or provider_factory.default_mailbox_key()
        ).strip()
        if not resolved_key:
            raise ProviderUnavailableError("No mailbox provider was resolved")

        try:
            before_ids = list(mailbox.get_current_ids(account) or [])
        except Exception:
            before_ids = []

        account.extra = normalize_mailbox_extra({**(account.extra or {}), "mailbox_provider_key": resolved_key})
        return _save_mailbox_session(mailbox, account, resolved_key, api_key_id, before_ids)
    except ProviderError:
        raise
    except Exception as exc:
        raise ProviderUpstreamError("Mailbox provider failed") from exc


def _wait_mailbox(
    handle: str,
    api_key_id: int | None,
    keyword: str,
    timeout: int,
    pattern: str | None,
    ignore_existing: bool,
    link: bool,
    enforce_owner: bool,
    use_stored_before_ids: bool = True,
) -> dict:
    validated_timeout = _validate_timeout(timeout, maximum=180)
    row, (mailbox, account, before_ids) = _load(handle, api_key_id, "mailbox", enforce_owner)
    try:
        _ensure_mailbox_read_auth(mailbox, account, lambda: _persist_mailbox_context(handle, account, before_ids))
        if ignore_existing:
            before_ids.update(mailbox.get_current_ids(account) or [])
            _persist_mailbox_context(handle, account, before_ids)
            effective_before_ids = set(before_ids)
        elif use_stored_before_ids:
            effective_before_ids = set(before_ids)
        else:
            effective_before_ids = set()
        if link:
            value = mailbox.wait_for_link(
                account, keyword=keyword, timeout=validated_timeout, before_ids=effective_before_ids,
            )
            field = "link"
        else:
            value = mailbox.wait_for_code(
                account,
                keyword=keyword,
                timeout=validated_timeout,
                before_ids=effective_before_ids,
                code_pattern=pattern,
            )
            field = "code"
        _persist_mailbox_context(handle, account, before_ids)
        merged_result = {**row.get_result(), field: value}
        _sessions.update(handle, result=merged_result)
        return {field: value, "provider_key": row.provider_key, "session_id": handle, "email": row.resource_value}
    except TimeoutError as exc:
        raise ProviderTimeoutError("Mailbox wait timed out") from exc
    except NotImplementedError as exc:
        raise ProviderUnsupportedError("Mailbox operation is not supported") from exc
    except MailboxContextError as exc:
        raise ProviderHandleNotFoundError("Mailbox context not found") from exc
    except ProviderError:
        raise
    except Exception as exc:
        raise ProviderUpstreamError("Mailbox provider failed") from exc
    finally:
        _persist_mailbox_context(handle, account, before_ids)


def wait_mailbox_code(
    mailbox_id: str,
    *,
    api_key_id: int | None = None,
    keyword: str = "",
    timeout: int = 120,
    code_pattern: str | None = None,
    ignore_existing: bool = False,
    enforce_owner: bool = True,
    use_stored_before_ids: bool = True,
) -> dict:
    return _wait_mailbox(
        mailbox_id,
        api_key_id,
        keyword,
        timeout,
        code_pattern,
        ignore_existing,
        False,
        enforce_owner,
        use_stored_before_ids,
    )


def wait_mailbox_link(
    mailbox_id: str,
    *,
    api_key_id: int | None = None,
    keyword: str = "",
    timeout: int = 120,
    ignore_existing: bool = False,
    enforce_owner: bool = True,
    use_stored_before_ids: bool = True,
) -> dict:
    return _wait_mailbox(
        mailbox_id,
        api_key_id,
        keyword,
        timeout,
        None,
        ignore_existing,
        True,
        enforce_owner,
        use_stored_before_ids,
    )


def list_account_resources(query: str = "", provider_type: str = "mailbox", limit: int = 30) -> dict:
    if provider_type not in {"mailbox", "sms"}:
        raise ProviderBadRequestError("provider_type must be mailbox or sms")
    if not isinstance(limit, int) or isinstance(limit, bool) or limit < 1:
        raise ProviderBadRequestError("limit must be between 1 and 100")
    limit = min(limit, 100)
    statement = select(AccountProviderResourceModel, AccountModel).join(
        AccountModel, AccountModel.id == AccountProviderResourceModel.account_id,
    ).where(AccountProviderResourceModel.provider_type == provider_type)
    if query.strip():
        needle = query.strip()
        statement = statement.where(
            AccountProviderResourceModel.resource_value.icontains(needle, autoescape=True)
            | AccountProviderResourceModel.resource_id.icontains(needle, autoescape=True)
            | AccountModel.email.icontains(needle, autoescape=True)
            | AccountProviderResourceModel.provider_key.icontains(needle, autoescape=True)
        )
    with Session(engine) as session:
        total = session.exec(select(func.count()).select_from(statement.subquery())).one()
        rows = session.exec(statement.order_by(AccountProviderResourceModel.id.desc()).limit(limit)).all()
    items = [{
        "id": row.id, "account_id": row.account_id, "account_email": account.email,
        "platform": account.platform, "provider_type": row.provider_type,
        "provider_key": row.provider_key, "resource_id": row.resource_id,
        "resource_value": row.resource_value,
    } for row, account in rows[:limit]]
    return {"items": items, "total": total}


def _account_resource_mailbox(resource_id: int):
    with Session(engine) as session:
        row = session.get(AccountProviderResourceModel, resource_id)
        if row is None or row.provider_type != "mailbox":
            raise ProviderHandleNotFoundError("Mailbox account resource not found")
        account_row = session.get(AccountModel, row.account_id)
        if account_row is None:
            raise ProviderHandleNotFoundError("Mailbox account resource not found")
        credentials = row.get_credentials()
        account = _mailbox_account(
            email=row.resource_value or account_row.email, external_id=row.resource_id, extra=credentials,
        )
        key = row.provider_key
    try:
        mailbox = provider_factory.create_saved_mailbox(key)
        return mailbox, account, key
    except Exception as exc:
        raise ProviderUnavailableError(f"Mailbox provider {key} is unavailable") from exc


def _direct_mailbox_account(provider_key: str | None, email: str, external_id: str):
    key = _clean_key(provider_key)
    if not key:
        raise ProviderBadRequestError("Direct mailbox target requires provider_key")
    definition, _ = _enabled("mailbox", key)
    if not isinstance(email, str) or not isinstance(external_id, str):
        raise ProviderBadRequestError("email and external_id must be strings")
    fields = {"email": email.strip(), "external_id": external_id.strip()}
    if definition.driver_type == "instant_mail_api":
        if not any(fields.values()):
            raise ProviderBadRequestError("Direct mailbox target requires email or external_id")
    else:
        missing = [field for field in _mailbox_direct_fields(definition.driver_type) if not fields[field]]
        if missing:
            raise ProviderBadRequestError(f"Direct mailbox target requires {', '.join(missing)}")
    return key, _mailbox_account(**fields, extra={"mailbox_provider_key": key})


def bind_mailbox_session(*, provider_key: str, email: str = "", external_id: str = "") -> dict:
    key, account = _direct_mailbox_account(provider_key, email, external_id)
    try:
        mailbox = provider_factory.create_saved_mailbox(key)
        _ensure_mailbox_read_auth(mailbox, account)
    except Exception as exc:
        raise ProviderUpstreamError("Mailbox provider authentication or initialization failed") from exc
    result = _save_mailbox_session(mailbox, account, key, None, [])
    return {**result, "session_id": result["mailbox_id"]}


def _persist_resource_mailbox(resource_id: int, account: MailboxAccount) -> None:
    with Session(engine) as session:
        resource = session.get(AccountProviderResourceModel, resource_id)
        if resource is not None:
            resource.set_credentials(mailbox_context(account.extra))
            session.commit()


def _resolve_mailbox_target(session_id, account_resource_id, provider_key, email, external_id):
    targets = sum((bool(session_id), account_resource_id is not None, bool(provider_key or email or external_id)))
    if targets != 1:
        raise ProviderBadRequestError("Provide exactly one mailbox target")
    if session_id:
        row, (mailbox, account, before_ids) = _load(
            session_id, api_key_id=None, kind="mailbox", enforce_owner=False,
        )
        return mailbox, account, row.provider_key, lambda: _persist_mailbox_context(session_id, account, before_ids)
    if account_resource_id is not None:
        mailbox, account, key = _account_resource_mailbox(account_resource_id)
        return mailbox, account, key, lambda: _persist_resource_mailbox(account_resource_id, account)
    key, account = _direct_mailbox_account(provider_key, email, external_id)
    try:
        mailbox = provider_factory.create_saved_mailbox(key)
    except Exception as exc:
        raise ProviderUnavailableError(f"Mailbox provider {key} is unavailable") from exc
    return mailbox, account, key, None


@contextmanager
def _read_mailbox(session_id, account_resource_id, provider_key, email, external_id):
    mailbox, account, key, persist = _resolve_mailbox_target(session_id, account_resource_id, provider_key, email, external_id)
    try:
        _ensure_mailbox_read_auth(mailbox, account)
        yield mailbox, account, key
    except TimeoutError as exc:
        raise ProviderTimeoutError("Mailbox read timed out") from exc
    except NotImplementedError as exc:
        raise ProviderUnsupportedError("Mailbox operation is not supported") from exc
    except MailboxMessageNotFoundError as exc:
        raise ProviderMessageNotFoundError("Mailbox message not found") from exc
    except MailboxContextError as exc:
        raise ProviderHandleNotFoundError("Mailbox context not found") from exc
    except Exception as exc:
        raise ProviderUpstreamError("Mailbox provider failed") from exc
    finally:
        if persist is not None:
            try:
                persist()
            except Exception as exc:
                raise ProviderUpstreamError("Mailbox context could not be persisted") from exc


def list_mailbox_messages(
    *, session_id: str | None = None, account_resource_id: int | None = None,
    provider_key: str | None = None, email: str = "", external_id: str = "",
    limit: int = 20, cursor: str | None = None,
) -> dict:
    if not isinstance(limit, int) or isinstance(limit, bool) or not 1 <= limit <= 100:
        raise ProviderBadRequestError("limit must be between 1 and 100")
    with _read_mailbox(session_id, account_resource_id, provider_key, email, external_id) as (mailbox, account, key):
        page = mailbox.list_messages(account, limit=limit, cursor=cursor)
        return {
            "items": [
                {"id": item.id, "subject": item.subject, "sender": item.sender,
                 "received_at": item.received_at, "preview": item.preview}
                for item in page.items
            ],
            "has_more": bool(page.has_more),
            "next_cursor": page.next_cursor,
            "is_complete": bool(page.is_complete),
            "session_id": session_id or None,
            "provider_key": key,
            "email": account.email,
        }


def get_mailbox_message(
    *, message_id: str, session_id: str | None = None, account_resource_id: int | None = None,
    provider_key: str | None = None, email: str = "", external_id: str = "",
) -> dict:
    if not isinstance(message_id, str) or not message_id.strip():
        raise ProviderBadRequestError("message_id is required")
    with _read_mailbox(session_id, account_resource_id, provider_key, email, external_id) as (mailbox, account, _):
        detail = mailbox.get_message(account, message_id)
        return {
            "id": detail.id, "subject": detail.subject, "sender": detail.sender, "to": detail.to,
            "received_at": detail.received_at, "preview": detail.preview,
            "body_text": detail.body_text, "body_html": detail.body_html,
        }


def _captcha(provider_key: str | None):
    key = _clean_key(provider_key)
    if key:
        _enabled("captcha", key)
    else:
        enabled = _settings.list_enabled("captcha")
        if not enabled:
            raise ProviderUnavailableError("No enabled captcha provider is available")
        key = enabled[0][1].provider_key
    return key, provider_factory.create_captcha_solver(key, {})


def _solve_captcha(method: str, args: tuple, provider_key: str | None) -> dict:
    try:
        key, solver = _captcha(provider_key)
        solver.ensure_ready()
        field = "token" if method == "solve_turnstile" else "text"
        return {field: getattr(solver, method)(*args), "provider_key": key}
    except ProviderError:
        raise
    except NotImplementedError as exc:
        raise ProviderUnsupportedError("Captcha operation is not supported") from exc
    except TimeoutError as exc:
        raise ProviderTimeoutError("Captcha provider timed out") from exc
    except Exception as exc:
        raise ProviderUpstreamError("Captcha provider failed") from exc


def solve_turnstile(page_url: str, site_key: str, provider_key: str | None = None) -> dict:
    if not isinstance(page_url, str) or not page_url.strip() or not isinstance(site_key, str) or not site_key.strip():
        raise ProviderBadRequestError("page_url and site_key are required")
    return _solve_captcha("solve_turnstile", (page_url, site_key), provider_key)


def solve_image(image_b64: str, provider_key: str | None = None) -> dict:
    if not isinstance(image_b64, str) or not image_b64.strip():
        raise ProviderBadRequestError("image_b64 is required")
    return _solve_captcha("solve_image", (image_b64,), provider_key)


def rent_sms(
    api_key_id: int | None = None,
    service: str = "",
    country: str = "",
    provider_key: str | None = None,
) -> dict:
    if not isinstance(service, str) or not service.strip():
        raise ProviderBadRequestError("service is required")
    try:
        key = _clean_key(provider_key) or _settings.get_default_provider_key("sms")
        if not key:
            raise ProviderUnavailableError("No enabled SMS provider is available")
        definition, setting = _enabled("sms", key)
        provider = provider_factory.create_configured_provider(
            definition, {**setting.get_config(), **setting.get_auth()},
        )
        activation = provider.get_number(service=service, country=country)
        handle = _new_id("sms")
        expires = _now() + timedelta(minutes=20)
        resolved_country = activation.country or country
        row = ProviderSessionModel(
            id=handle,
            api_key_id=api_key_id,
            provider_type="sms",
            provider_key=key,
            external_id=activation.activation_id,
            resource_value=activation.phone_number,
            expires_at=expires,
        )
        row.set_context({"service": service, "country": resolved_country, "metadata": activation.metadata or {}})
        _sessions.create(row)
        with _lock:
            _cache[handle] = (provider, expires)
        return {
            "id": handle,
            "external_id": activation.activation_id,
            "phone_number": activation.phone_number,
            "country": resolved_country,
            "provider_key": key,
            "expires_at": expires,
        }
    except ProviderError:
        raise
    except Exception as exc:
        raise ProviderUpstreamError("SMS provider failed") from exc


def wait_sms_code(
    activation_id: str,
    *,
    api_key_id: int | None = None,
    timeout: int = 120,
    enforce_owner: bool = True,
) -> dict:
    validated_timeout = _validate_timeout(timeout, maximum=180)
    row, provider = _load(activation_id, api_key_id, "sms", enforce_owner)
    try:
        code = provider.get_code(row.external_id, timeout=validated_timeout)
        if not code:
            raise ProviderTimeoutError("SMS code wait timed out")
        merged_result = {**row.get_result(), "code": code}
        _sessions.update(activation_id, result=merged_result)
        return {
            "code": code,
            "provider_key": row.provider_key,
            "session_id": activation_id,
            "external_id": row.external_id,
        }
    except TimeoutError as exc:
        raise ProviderTimeoutError("SMS code wait timed out") from exc
    except ProviderError:
        raise
    except Exception as exc:
        raise ProviderUpstreamError("SMS provider failed") from exc


def _finish_sms(handle: str, api_key_id: int | None, complete: bool, enforce_owner: bool) -> dict:
    row, provider = _load(handle, api_key_id, "sms", enforce_owner)
    try:
        if complete:
            provider.report_success(row.external_id)
        else:
            provider.cancel(row.external_id)
        status = "completed" if complete else "cancelled"
        _sessions.update(handle, status=status, result={**row.get_result(), "status": status}, closed_at=_now())
        with _lock:
            _cache.pop(handle, None)
        return {
            "ok": True,
            "provider_key": row.provider_key,
            "session_id": handle,
            "external_id": row.external_id,
        }
    except ProviderError:
        raise
    except Exception as exc:
        raise ProviderUpstreamError("SMS provider failed") from exc


def complete_sms(activation_id: str, *, api_key_id: int | None = None, enforce_owner: bool = True) -> dict:
    return _finish_sms(activation_id, api_key_id, True, enforce_owner)


def cancel_sms(activation_id: str, *, api_key_id: int | None = None, enforce_owner: bool = True) -> dict:
    return _finish_sms(activation_id, api_key_id, False, enforce_owner)


def sms_external(provider_key: str, external_id: str, action: str, timeout: int = 120) -> dict:
    key = _clean_key(provider_key)
    if not key or not isinstance(external_id, str) or not external_id.strip():
        raise ProviderBadRequestError("provider_key and external_id are required")
    validated_timeout = _validate_timeout(timeout) if action == "wait_code" else timeout
    try:
        definition, setting = _enabled("sms", key)
        provider = provider_factory.create_configured_provider(
            definition, {**setting.get_config(), **setting.get_auth()},
        )
        if action == "wait_code":
            code = provider.get_code(external_id, timeout=validated_timeout)
            if not code:
                raise ProviderTimeoutError("SMS code wait timed out")
            return {"code": code, "provider_key": key, "session_id": None, "external_id": external_id}
        if action == "complete":
            provider.report_success(external_id)
        else:
            provider.cancel(external_id)
        return {"ok": True, "provider_key": key, "session_id": None, "external_id": external_id}
    except ProviderError:
        raise
    except TimeoutError as exc:
        raise ProviderTimeoutError("SMS code wait timed out") from exc
    except NotImplementedError as exc:
        raise ProviderUnsupportedError("SMS operation is not supported") from exc
    except Exception as exc:
        raise ProviderUpstreamError("SMS provider failed") from exc


def acquire_proxy(provider_key: str | None = None, allow_static_fallback: bool = True) -> dict:
    key = _clean_key(provider_key)
    if key:
        _enabled("proxy", key)
        try:
            proxy = provider_factory.create_proxy_provider(key).get_proxy()
        except Exception as exc:
            raise ProviderUnavailableError("Proxy provider is unavailable") from exc
        if not proxy:
            raise ProviderUnavailableError("Proxy provider returned no proxy")
        return {"proxy_url": proxy, "source": key}

    for setting, definition in _settings.list_enabled("proxy"):
        try:
            proxy = provider_factory.create_configured_provider(
                definition, {**setting.get_config(), **setting.get_auth()},
            ).get_proxy()
            if proxy:
                return {"proxy_url": proxy, "source": definition.provider_key}
        except Exception:
            pass

    if allow_static_fallback:
        proxies = [proxy for proxy in ProxiesRepository().list() if proxy.is_active]
        if proxies:
            return {"proxy_url": proxies[0].url, "source": "static_pool"}
    raise ProviderUnavailableError("No proxy is available")


def answer_vision(
    prompt: str,
    images: list[str],
    timeout: int = 60,
    provider_key: str | None = None,
) -> dict:
    if (
        not isinstance(prompt, str)
        or not prompt.strip()
        or not isinstance(images, list)
        or not images
        or any(not isinstance(item, str) or not item for item in images)
    ):
        raise ProviderBadRequestError("prompt and images are required")
    validated_timeout = _validate_timeout(timeout, maximum=120)
    key = _clean_key(provider_key)
    try:
        if key:
            _enabled("vision", key)
            solver = provider_factory.create_vision_solver(key)
        else:
            providers = provider_factory.list_enabled_vision_providers({})
            if not providers:
                raise ProviderUnavailableError("No enabled vision provider is available")
            solver = providers[0]
        result = solver.answer_images(prompt=prompt, images=images, timeout=validated_timeout) or {}
        return {
            "answer": result.get("answer"),
            "raw": str(result.get("raw") or ""),
            "error": str(result.get("error") or ""),
            "provider_key": key or solver.provider_key,
        }
    except ProviderError:
        raise
    except TimeoutError as exc:
        raise ProviderTimeoutError("Vision provider timed out") from exc
    except NotImplementedError as exc:
        raise ProviderUnsupportedError("Vision operation is not supported") from exc
    except Exception as exc:
        raise ProviderUpstreamError("Vision provider failed") from exc
