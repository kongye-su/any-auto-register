"""Shared provider service layer used by /v1/* and /api/provider-workbench/*."""
from __future__ import annotations

import secrets
from datetime import datetime, timedelta, timezone
from threading import Lock

from app.providers import provider_factory
from db.database import ProviderSessionModel, as_utc
from db.provider_sessions_repository import ProviderSessionsRepository
from db.provider_settings_repository import ProviderSettingsRepository
from db.proxies_repository import ProxiesRepository
from providers.mailbox.base import MailboxAccount, MailboxContextError


class ProviderError(Exception):
    pass


class ProviderBadRequestError(ProviderError):
    pass


class ProviderHandleNotFoundError(ProviderError):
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

    try:
        if kind == "mailbox":
            provider = provider_factory.create_saved_mailbox(row.provider_key)
            context = row.get_context()
            account = MailboxAccount(
                email=row.resource_value,
                account_id=row.external_id,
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

        account = mailbox.get_email()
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

        handle = _new_id("mbx")
        expires = _now() + timedelta(minutes=30)
        row = ProviderSessionModel(
            id=handle,
            api_key_id=api_key_id,
            provider_type="mailbox",
            provider_key=resolved_key,
            external_id=account.account_id or "",
            resource_value=account.email,
            expires_at=expires,
        )
        row.set_context({"extra": account.extra or {}, "before_ids": before_ids})
        _sessions.create(row)
        with _lock:
            _cache[handle] = ((mailbox, account, set(before_ids)), expires)
        return {
            "mailbox_id": handle,
            "email": account.email,
            "provider_key": resolved_key,
            "expires_at": expires,
        }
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
) -> dict:
    validated_timeout = _validate_timeout(timeout, maximum=180)
    row, (mailbox, account, before_ids) = _load(handle, api_key_id, "mailbox", enforce_owner)
    try:
        if ignore_existing:
            before_ids.update(mailbox.get_current_ids(account) or [])
            _sessions.update(
                handle,
                context={"extra": account.extra or {}, "before_ids": list(before_ids)},
            )
        if link:
            value = mailbox.wait_for_link(
                account, keyword=keyword, timeout=validated_timeout, before_ids=before_ids,
            )
            field = "link"
        else:
            value = mailbox.wait_for_code(
                account,
                keyword=keyword,
                timeout=validated_timeout,
                before_ids=before_ids,
                code_pattern=pattern,
            )
            field = "code"
        merged_result = {**row.get_result(), field: value}
        _sessions.update(handle, result=merged_result)
        return {field: value, "provider_key": row.provider_key, "session_id": handle}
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


def wait_mailbox_code(
    mailbox_id: str,
    *,
    api_key_id: int | None = None,
    keyword: str = "",
    timeout: int = 120,
    code_pattern: str | None = None,
    ignore_existing: bool = False,
    enforce_owner: bool = True,
) -> dict:
    return _wait_mailbox(
        mailbox_id, api_key_id, keyword, timeout, code_pattern, ignore_existing, False, enforce_owner,
    )


def wait_mailbox_link(
    mailbox_id: str,
    *,
    api_key_id: int | None = None,
    keyword: str = "",
    timeout: int = 120,
    ignore_existing: bool = False,
    enforce_owner: bool = True,
) -> dict:
    return _wait_mailbox(
        mailbox_id, api_key_id, keyword, timeout, None, ignore_existing, True, enforce_owner,
    )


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
        return {"code": code, "provider_key": row.provider_key, "session_id": activation_id}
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
        _sessions.update(handle, status="completed" if complete else "cancelled", closed_at=_now())
        with _lock:
            _cache.pop(handle, None)
        return {"ok": True, "provider_key": row.provider_key, "session_id": handle}
    except ProviderError:
        raise
    except Exception as exc:
        raise ProviderUpstreamError("SMS provider failed") from exc


def complete_sms(activation_id: str, *, api_key_id: int | None = None, enforce_owner: bool = True) -> dict:
    return _finish_sms(activation_id, api_key_id, True, enforce_owner)


def cancel_sms(activation_id: str, *, api_key_id: int | None = None, enforce_owner: bool = True) -> dict:
    return _finish_sms(activation_id, api_key_id, False, enforce_owner)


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
