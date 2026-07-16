from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from application.account_checks import AccountChecksService

router = APIRouter(prefix="/accounts", tags=["account-checks"])
service = AccountChecksService()


class CheckSelectedAccountsRequest(BaseModel):
    platform: str
    ids: list[int] = Field(default_factory=list)


@router.post("/check-selected")
def check_selected_accounts(body: CheckSelectedAccountsRequest):
    try:
        return service.check_selected_async(body.platform, body.ids)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
