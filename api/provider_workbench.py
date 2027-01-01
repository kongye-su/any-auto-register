from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Body, HTTPException, Query, status
from fastapi.exceptions import RequestValidationError
from fastapi.routing import APIRoute
from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt

from api.schemas import OkResponse

from app.providers import provider_service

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
    provider_key: str | None = Field(default=None, description="指定邮箱 Provider 标识（留空则使用默认配置）")


class MailboxWait(RequestBody):
    session_id: str | None = Field(default=None, description="已有服务会话 ID（与 account_resource_id、外部直连三选一）")
    account_resource_id: StrictInt | None = Field(default=None, description="账号关联邮箱资源 ID（服务端自动加载凭据）")
    provider_key: str | None = Field(default=None, description="外部直连模式下的邮箱 Provider 标识")
    email: str = Field(default="", description="外部直连模式下的邮箱地址")
    external_id: str = Field(default="", description="外部直连模式下的上游资源 ID")
    keyword: str = Field(default="", description="邮件筛选关键词")
    timeout: int = Field(default=120, ge=1, le=180, description="最长等待秒数（1-180）")
    code_pattern: str | None = Field(default=None, description="自定义验证码提取正则表达式")
    ignore_existing: StrictBool = Field(default=True, description="是否忽略请求前已存在的历史邮件")


class SmsRent(RequestBody):
    service: str = Field(description="接码业务代码")
    country: str = Field(default="", description="国家/地区代码（留空由供应商默认或自动选国）")
    provider_key: str | None = Field(default=None, description="指定接码 Provider 标识")


class SmsAction(RequestBody):
    session_id: str | None = Field(default=None, description="已有接码会话 ID（与 provider_key+external_id 二选一）")
    provider_key: str | None = Field(default=None, description="外部直连模式下的接码 Provider 标识")
    external_id: str | None = Field(default=None, description="外部直连模式下的上游 activation_id")
    timeout: int = Field(default=120, ge=1, le=180, description="等待验证码超时秒数（1-180）")


class ProviderOption(BaseModel):
    provider_type: str = Field(description="服务域类型")
    provider_key: str = Field(description="Provider 标识键")
    driver_type: str = Field(description="Provider 驱动类型")
    label: str = Field(description="展示名称")
    description: str = Field(description="说明")
    is_default: bool = Field(description="是否为默认 Provider")
    direct_fields: list[str] = Field(description="外部直连字段")
    external_id_label: str | None = Field(default=None, description="外部 ID 标签", exclude_if=lambda value: value is None)


class ProviderOptions(BaseModel):
    mailbox: list[ProviderOption] = Field(description="可用的邮箱 Provider 列表")
    sms: list[ProviderOption] = Field(description="可用的接码 Provider 列表")


class AccountResource(BaseModel):
    id: int = Field(description="资源记录 ID")
    account_id: int = Field(description="所属账号 ID")
    account_email: str = Field(description="所属账号邮箱")
    platform: str = Field(description="所属平台")
    provider_type: str = Field(description="服务域类型")
    provider_key: str = Field(description="Provider 标识键")
    resource_id: str = Field(description="上游资源 ID")
    resource_value: str = Field(description="资源展示值（邮箱地址或手机号）")


class AccountResourceList(BaseModel):
    items: list[AccountResource] = Field(description="匹配的账号关联资源列表（不含敏感凭据）")
    total: int = Field(description="匹配总数")


class MailboxAccount(BaseModel):
    mailbox_id: str = Field(description="邮箱会话句柄 ID")
    session_id: str = Field(description="持久化会话 ID")
    email: str = Field(description="分配得到的邮箱地址")
    provider_key: str = Field(description="实际使用的邮箱 Provider 标识")
    external_id: str = Field(description="上游邮箱外部 ID")
    expires_at: datetime | None = Field(description="会话过期时间")


class WaitResult(BaseModel):
    code: str | None = Field(default=None, description="提取到的验证码")
    link: str | None = Field(default=None, description="提取到的验证链接")
    provider_key: str | None = Field(default=None, description="实际使用的 Provider 标识")
    session_id: str | None = Field(default=None, description="关联会话 ID")
    email: str | None = Field(default=None, description="目标邮箱地址")
    external_id: str | None = Field(default=None, description="上游资源 ID")
    ok: bool | None = Field(default=None, description="状态类操作是否成功")
    status: str | None = Field(default=None, description="更新后的会话状态")


class SmsActivation(BaseModel):
    id: str = Field(description="接码会话句柄 ID")
    session_id: str = Field(description="持久化会话 ID")
    phone_number: str = Field(description="租用得到的手机号")
    country: str = Field(description="号码所属国家代码")
    provider_key: str = Field(description="实际使用的接码 Provider 标识")
    external_id: str = Field(description="上游 activation_id")
    expires_at: datetime | None = Field(description="会话过期时间")


def _call(operation):
    try:
        return operation()
    except tuple(_ERROR_STATUS) as exc:
        raise HTTPException(_ERROR_STATUS[type(exc)], str(exc)) from exc


@router.get("/providers", response_model=ProviderOptions, summary="获取工作台可用的邮箱与接码 Provider")
def list_providers():
    return provider_service.list_workbench_providers()


@router.get("/account-resources", response_model=AccountResourceList, summary="搜索已保存的账号邮箱资源")
def list_account_resources(
    q: str = "", provider_type: str = "mailbox", limit: int = Query(default=30, ge=1, le=100),
):
    return _call(lambda: provider_service.list_account_resources(q, provider_type, limit))


@router.post("/mailbox/accounts", response_model=MailboxAccount, status_code=status.HTTP_201_CREATED, summary="在工作台分配新临时邮箱")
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
        provider_key=body.provider_key, email=body.email, external_id=body.external_id,
        keyword=body.keyword, timeout=body.timeout, code_pattern=body.code_pattern,
        ignore_existing=body.ignore_existing, link=link,
    ))
    return {"link" if link else "code": result["link" if link else "code"],
            "provider_key": result["provider_key"], "session_id": result["session_id"], "email": result["email"]}


@router.post("/mailbox/wait-code", response_model=WaitResult, summary="在工作台等待邮箱验证码")
def wait_mailbox_code(body: MailboxWait):
    return _mailbox_wait(body, False)


@router.post("/mailbox/wait-link", response_model=WaitResult, summary="在工作台等待邮箱验证链接")
def wait_mailbox_link(body: MailboxWait):
    return _mailbox_wait(body, True)


@router.post("/sms/activations", response_model=SmsActivation, status_code=status.HTTP_201_CREATED, summary="在工作台租用新接码号码")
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


@router.post("/sms/wait-code", response_model=WaitResult, summary="在工作台等待短信验证码")
def wait_sms_code(body: SmsAction):
    return _sms_action(body, "wait_code")


@router.post("/sms/complete", response_model=WaitResult, summary="在工作台标记接码完成")
def complete_sms(body: SmsAction):
    return _sms_action(body, "complete")


@router.delete("/sms/activations", response_model=WaitResult, summary="在工作台取消并释放接码号码")
def cancel_sms(body: SmsAction):
    return _sms_action(body, "cancel")
