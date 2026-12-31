from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from api.schemas import ErrorDetail
from app.accounts.account_checks import AccountChecksService

router = APIRouter(prefix="/accounts", tags=["account-checks"])
service = AccountChecksService()


class CheckAccountsRequest(BaseModel):
    platform: str
    ids: list[int] = Field(default_factory=list)


class TaskProgressResponse(BaseModel):
    current: int
    total: int


class AcceptedTaskResponse(BaseModel):
    task_id: str
    type: str
    platform: str
    status: str
    progress_detail: TaskProgressResponse
    success: int
    error_count: int
    error: str
    created_at: str | None
    started_at: str | None
    finished_at: str | None
    result: dict[str, Any]
    terminal: bool
    cancellable: bool


@router.post(
    "/checks", status_code=202, response_model=AcceptedTaskResponse, summary="Queue an account check",
    responses={400: {"model": ErrorDetail}},
)
def check_accounts(body: CheckAccountsRequest):
    try:
        return service.check_async(body.platform, body.ids)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
