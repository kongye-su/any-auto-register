from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Body, HTTPException, Query, status
from fastapi.exceptions import RequestValidationError
from fastapi.routing import APIRoute
from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt

from api.schemas import OkResponse

from app.providers import api_keys, provider_service

class _AdminRoute(APIRoute):
    def get_route_handler(self):
        handler = super().get_route_handler()

        async def validated(request):
            try:
                return await handler(request)
            except RequestValidationError:
                raise HTTPException(400, "Invalid request parameters") from None

        return validated


router = APIRouter(prefix="/provider-workbench", tags=["provider-workbench"], route_class=_AdminRoute)
_ERROR_STATUS = {
    provider_service.ProviderBadRequestError: 400,
    provider_service.ProviderHandleNotFoundError: 404,
    provider_service.ProviderUnsupportedError: 501,
    provider_service.ProviderUpstreamError: 502,
    provider_service.ProviderUnavailableError: 503,
    provider_service.ProviderTimeoutError: 504,
}


class RequestBody(BaseModel):
    model_config = ConfigDict(extra="forbid")


class MailboxAllocate(RequestBody):
    provider_key: str | None = None


class MailboxWait(RequestBody):
    session_id: str | None = None
    account_resource_id: StrictInt | None = None
    provider_key: str | None = None
    email: str = ""
    external_id: str = ""
    extra: dict = Field(default_factory=dict)
    keyword: str = ""
    timeout: int = Field(default=120, ge=1, le=180)
    code_pattern: str | None = None
    ignore_existing: StrictBool = True


class SmsRent(RequestBody):
    service: str
    country: str = ""
    provider_key: str | None = None


class SmsAction(RequestBody):
    session_id: str | None = None
    provider_key: str | None = None
    external_id: str | None = None
    timeout: int = Field(default=120, ge=1, le=180)


class ProviderOption(BaseModel):
    provider_type: str
    provider_key: str
    label: str
    description: str
    is_default: bool


class ProviderOptions(BaseModel):
    mailbox: list[ProviderOption]
    sms: list[ProviderOption]


class AccountResource(BaseModel):
    id: int
    account_id: int
    account_email: str
    platform: str
    provider_type: str
    provider_key: str
    resource_id: str
    resource_value: str


class AccountResourceList(BaseModel):
    items: list[AccountResource]
    total: int


class MailboxAccount(BaseModel):
    mailbox_id: str
    session_id: str
    email: str
    provider_key: str
    external_id: str
    expires_at: datetime | None


class WaitResult(BaseModel):
    code: str | None = None
    link: str | None = None
    provider_key: str | None = None
    session_id: str | None = None
    email: str | None = None
    external_id: str | None = None
    ok: bool | None = None
    status: str | None = None


class SmsActivation(BaseModel):
    id: str
    session_id: str
    phone_number: str
    country: str
    provider_key: str
    external_id: str
    expires_at: datetime | None


def _call(operation):
    try:
        return operation()
    except tuple(_ERROR_STATUS) as exc:
        raise HTTPException(_ERROR_STATUS[type(exc)], str(exc)) from exc


@router.get("/providers", response_model=ProviderOptions, summary="List workbench providers")
def list_providers():
    items = api_keys.discover_providers(("mailbox", "sms"))
    return {kind: [item for item in items if item["provider_type"] == kind] for kind in ("mailbox", "sms")}


@router.get("/account-resources", response_model=AccountResourceList, summary="Search saved account resources")
def list_account_resources(
    q: str = "", provider_type: str = "mailbox", limit: int = Query(default=30, ge=1, le=100),
):
    return _call(lambda: provider_service.list_account_resources(q, provider_type, limit))


@router.post("/mailbox/accounts", response_model=MailboxAccount, status_code=status.HTTP_201_CREATED, summary="Allocate a mailbox account")
def allocate_mailbox(body: MailboxAllocate = Body(default_factory=MailboxAllocate)):
    result = _call(lambda: provider_service.allocate_mailbox(api_key_id=None, provider_key=body.provider_key))
    return {
        "mailbox_id": result["mailbox_id"], "session_id": result["mailbox_id"],
        "email": result["email"], "provider_key": result["provider_key"],
        "external_id": result["external_id"],
        "expires_at": result["expires_at"],
    }


def _mailbox_wait(body: MailboxWait, link: bool):
    result = _call(lambda: provider_service.wait_mailbox_target(
        session_id=body.session_id, account_resource_id=body.account_resource_id,
        provider_key=body.provider_key, email=body.email, external_id=body.external_id, extra=body.extra,
        keyword=body.keyword, timeout=body.timeout, code_pattern=body.code_pattern,
        ignore_existing=body.ignore_existing, link=link,
    ))
    return {"link" if link else "code": result["link" if link else "code"],
            "provider_key": result["provider_key"], "session_id": result["session_id"], "email": result["email"]}


@router.post("/mailbox/wait-code", response_model=WaitResult, summary="Wait for a mailbox verification code")
def wait_mailbox_code(body: MailboxWait):
    return _mailbox_wait(body, False)


@router.post("/mailbox/wait-link", response_model=WaitResult, summary="Wait for a mailbox verification link")
def wait_mailbox_link(body: MailboxWait):
    return _mailbox_wait(body, True)


@router.post("/sms/activations", response_model=SmsActivation, status_code=status.HTTP_201_CREATED, summary="Rent an SMS activation")
def rent_sms(body: SmsRent):
    result = _call(lambda: provider_service.rent_sms(
        api_key_id=None, service=body.service, country=body.country, provider_key=body.provider_key,
    ))
    return {"id": result["id"], "session_id": result["id"], "phone_number": result["phone_number"],
            "country": result["country"], "provider_key": result["provider_key"],
            "external_id": result["external_id"], "expires_at": result["expires_at"]}


def _sms_action(body: SmsAction, action: str):
    has_session = bool(body.session_id)
    external_requested = bool(body.provider_key or body.external_id)
    has_external = bool(body.provider_key and body.external_id)
    if has_session == external_requested or (external_requested and not has_external):
        raise HTTPException(400, "Provide exactly one SMS target")
    if action == "wait_code":
        if has_session:
            return _call(lambda: provider_service.wait_sms_code(
                body.session_id, api_key_id=None, timeout=body.timeout, enforce_owner=False,
            ))
        return _call(lambda: provider_service.sms_external(body.provider_key, body.external_id, action, body.timeout))
    if has_session:
        fn = provider_service.complete_sms if action == "complete" else provider_service.cancel_sms
        return _call(lambda: fn(body.session_id, api_key_id=None, enforce_owner=False))
    return _call(lambda: provider_service.sms_external(body.provider_key, body.external_id, action))


@router.post("/sms/wait-code", response_model=WaitResult, summary="Wait for an SMS verification code")
def wait_sms_code(body: SmsAction):
    return _sms_action(body, "wait_code")


@router.post("/sms/complete", response_model=WaitResult, summary="Complete an SMS activation")
def complete_sms(body: SmsAction):
    return _sms_action(body, "complete")


@router.delete("/sms/activations", response_model=WaitResult, summary="Cancel an SMS activation")
def cancel_sms(body: SmsAction):
    return _sms_action(body, "cancel")
