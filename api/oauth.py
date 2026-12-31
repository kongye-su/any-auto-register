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
    ids: list[int] = Field(default_factory=list)
    mode: Literal["authorize", "refresh"] = "authorize"
    concurrency: int = Field(default=1, ge=1, le=5)
    use_proxy: bool = False


@router.post(
    "/grok/oauth-tasks", status_code=202, response_model=AcceptedTaskResponse,
    summary="Queue a Grok OAuth task", responses={400: {"model": ErrorDetail}},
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
