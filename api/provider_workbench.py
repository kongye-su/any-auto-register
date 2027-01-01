from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Body, HTTPException, Query, status
from fastapi.exceptions import RequestValidationError
from fastapi.routing import APIRoute
from pydantic import BaseModel, ConfigDict, Field, StrictInt

from api.schemas import ErrorDetail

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
    provider_service.ProviderMessageNotFoundError: 404,
    provider_service.ProviderUnsupportedError: 501,
    provider_service.ProviderUpstreamError: 502,
    provider_service.ProviderUnavailableError: 503,
    provider_service.ProviderTimeoutError: 504,
}
_MAILBOX_BIND_ERRORS = {
    400: {"model": ErrorDetail, "description": "请求参数无效或缺少必填的直连字段"},
    502: {"model": ErrorDetail, "description": "邮箱供应商初始化或认证失败"},
    503: {"model": ErrorDetail, "description": "邮箱供应商未启用或不可用"},
    "4XX": {"model": ErrorDetail, "description": "其他客户端错误"},
}
_MAILBOX_READ_ERRORS = {
    **_MAILBOX_BIND_ERRORS,
    400: {"model": ErrorDetail, "description": "请求参数无效或未提供唯一的邮箱目标"},
    404: {"model": ErrorDetail, "description": "会话已失效、邮箱上下文不存在或目标邮件不存在"},
    501: {"model": ErrorDetail, "description": "邮箱供应商不支持此读取操作"},
    502: {"model": ErrorDetail, "description": "邮箱供应商认证失败或上游读取异常"},
    504: {"model": ErrorDetail, "description": "读取邮箱时上游请求超时"},
}


class RequestBody(BaseModel):
    model_config = ConfigDict(extra="forbid")


class MailboxAllocate(RequestBody):
    provider_key: str | None = Field(default=None, description="指定邮箱 Provider 标识（留空则使用默认配置）")


class MailboxSessionBind(RequestBody):
    provider_key: str = Field(description="要绑定的邮箱 Provider 标识")
    email: str = Field(default="", description="待绑定的邮箱地址（按供应商声明填写）")
    external_id: str = Field(default="", description="待绑定的上游邮箱资源 ID（按供应商声明填写）")


class _MailboxTarget(RequestBody):
    session_id: str | None = Field(default=None, description="已有服务会话 ID（与 account_resource_id、外部直连三选一）")
    account_resource_id: StrictInt | None = Field(default=None, description="账号关联邮箱资源 ID（服务端自动加载凭据）")
    provider_key: str | None = Field(default=None, description="外部直连模式下的邮箱 Provider 标识")
    email: str = Field(default="", description="外部直连模式下的邮箱地址")
    external_id: str = Field(default="", description="外部直连模式下的上游资源 ID")


class MailboxMessageListRequest(_MailboxTarget):
    limit: StrictInt = Field(default=20, ge=1, le=100, description="单页邮件数量（1 至 100）")
    cursor: str | None = Field(default=None, description="上一页返回的分页游标")


class MailboxMessageDetailRequest(_MailboxTarget):
    message_id: str = Field(description="要读取的邮件 ID")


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
    email: str = Field(description="分配或绑定的邮箱地址")
    provider_key: str = Field(description="实际使用的邮箱 Provider 标识")
    external_id: str = Field(description="上游邮箱外部 ID")
    expires_at: datetime | None = Field(description="会话过期时间")


class MailboxMessageSummary(BaseModel):
    id: str = Field(description="邮件 ID")
    subject: str = Field(description="邮件主题")
    sender: str = Field(description="邮件发件人")
    received_at: str | None = Field(default=None, description="接收时间（ISO 8601，上游未提供时为空）")
    preview: str = Field(description="邮件正文摘要")


class MailboxMessageListResponse(BaseModel):
    items: list[MailboxMessageSummary] = Field(description="本页的邮件摘要列表")
    has_more: bool = Field(description="是否还有下一页")
    next_cursor: str | None = Field(default=None, description="请求下一页时使用的游标")
    is_complete: bool = Field(description="上游分页结果是否能覆盖整个邮箱")
    session_id: str | None = Field(default=None, description="读取所用的持久化会话 ID")
    provider_key: str = Field(description="实际使用的邮箱 Provider 标识")
    email: str = Field(description="目标邮箱地址")


class MailboxMessageDetailResponse(MailboxMessageSummary):
    to: str = Field(description="邮件收件人")
    body_text: str = Field(description="邮件纯文本正文")
    body_html: str = Field(description="邮件原始 HTML 正文")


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


@router.post(
    "/mailbox/sessions", status_code=status.HTTP_201_CREATED, response_model=MailboxAccount,
    responses=_MAILBOX_BIND_ERRORS, summary="绑定已有邮箱并创建可复用的工作台会话",
    description="按供应商要求提供直连字段，由服务端完成所需认证并保存会话。绑定操作不会拉取邮件。",
)
def bind_mailbox_session(body: MailboxSessionBind):
    return _call(lambda: provider_service.bind_mailbox_session(**body.model_dump()))


@router.post(
    "/mailbox/messages", status_code=status.HTTP_200_OK, response_model=MailboxMessageListResponse,
    responses=_MAILBOX_READ_ERRORS, summary="获取工作台邮箱的邮件摘要列表",
    description="传入会话 ID、账号资源 ID 或直连参数其中一组，按页读取邮件摘要。",
)
def list_mailbox_messages(body: MailboxMessageListRequest):
    return _call(lambda: provider_service.list_mailbox_messages(**body.model_dump()))


@router.post(
    "/mailbox/messages/detail", status_code=status.HTTP_200_OK, response_model=MailboxMessageDetailResponse,
    responses=_MAILBOX_READ_ERRORS, summary="读取工作台邮箱中的单封邮件详情",
    description="传入与列表相同的邮箱目标及所选邮件 ID，返回这封邮件的原始正文。",
)
def get_mailbox_message(body: MailboxMessageDetailRequest):
    return _call(lambda: provider_service.get_mailbox_message(**body.model_dump()))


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
