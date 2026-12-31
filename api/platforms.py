from __future__ import annotations

from fastapi import APIRouter
from pydantic import BaseModel

from app.platforms.platforms import PlatformsService

router = APIRouter(prefix="/platforms", tags=["platforms"])
service = PlatformsService()


class PlatformOptionResponse(BaseModel):
    value: str
    label: str


class PlatformResponse(BaseModel):
    name: str
    display_name: str
    version: str
    allowed_plans: list[str]
    supported_executors: list[str]
    supported_identity_modes: list[str]
    supported_oauth_providers: list[str]
    supported_executor_options: list[PlatformOptionResponse]
    supported_identity_mode_options: list[PlatformOptionResponse]
    supported_oauth_provider_options: list[PlatformOptionResponse]


@router.get("", response_model=list[PlatformResponse], summary="List platforms")
def list_platforms():
    return service.list_platforms()
