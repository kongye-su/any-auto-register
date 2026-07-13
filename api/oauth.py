from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from application.grok_oauth import GrokOAuthTaskService


router = APIRouter(prefix="/oauth", tags=["oauth"])
service = GrokOAuthTaskService()


class GrokOAuthRequest(BaseModel):
    ids: list[int] = Field(default_factory=list)
    mode: Literal["authorize", "refresh"] = "authorize"


@router.post("/grok")
def authorize_grok_accounts(body: GrokOAuthRequest):
    try:
        return service.create_oauth_task(body.ids, body.mode)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
