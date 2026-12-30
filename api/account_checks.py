from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.accounts.account_checks import AccountChecksService

router = APIRouter(prefix="/accounts", tags=["account-checks"])
service = AccountChecksService()


class CheckAccountsRequest(BaseModel):
    platform: str
    ids: list[int] = Field(default_factory=list)


@router.post("/check")
def check_accounts(body: CheckAccountsRequest):
    try:
        return service.check_async(body.platform, body.ids)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
