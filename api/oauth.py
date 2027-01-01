from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from api.account_checks import AcceptedTaskResponse
from api.schemas import ErrorDetail
from app.accounts.grok_oauth import GrokOAuthTaskService


router = APIRouter(prefix="/platforms", tags=["oauth"])
service = GrokOAuthTaskService()


class GrokOAuthRequest(BaseModel):
    ids: list[int] = Field(default_factory=list, description="目标 Grok 账号 ID 列表（留空表示按全部符合条件账号执行）")
    mode: Literal["authorize", "refresh"] = Field(default="authorize", description="执行模式：authorize（首次授权）或 refresh（刷新令牌）")
    concurrency: int = Field(default=1, ge=1, le=5, description="并发数（1-5）")
    use_proxy: bool = Field(default=False, description="是否通过代理执行 OAuth 流程")


@router.post(
    "/grok/oauth-tasks", status_code=202, response_model=AcceptedTaskResponse,
    summary="提交 Grok OAuth 授权/刷新任务", responses={400: {"model": ErrorDetail}},
)
def authorize_grok_accounts(body: GrokOAuthRequest):
    try:
        return service.create_oauth_task(
            body.ids,
            body.mode,
            concurrency=body.concurrency,
            use_proxy=body.use_proxy,
        )
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
