from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field, PositiveInt

from api.schemas import ErrorDetail, OkResponse
from app.providers.provider_definitions import ProviderDefinitionsService

router = APIRouter(prefix="/provider-definitions", tags=["provider-definitions"])
service = ProviderDefinitionsService()


class ProviderDefinitionRequest(BaseModel):
    provider_type: str
    provider_key: str
    label: str
    description: str = ""
    driver_type: str
    metadata: dict[str, object] = Field(default_factory=dict)


class ProviderField(BaseModel, extra="allow"):
    key: str
    label: str
    type: str | None = None
    category: str | None = None
    secret: bool | None = None
    default_value: str | None = None
    placeholder: str | None = None
    hint: str | None = None
    options: list[dict[str, str]] | None = None
    asyncUrl: str | None = None
    asyncValueKey: str | None = None
    asyncLabelKey: str | None = None


class ProviderDriverResponse(BaseModel):
    provider_type: str
    provider_key: str
    label: str
    description: str
    driver_type: str
    fields: list[ProviderField]


class ProviderDefinitionResponse(ProviderDriverResponse):
    id: int
    value: str
    is_builtin: bool
    category: str
    metadata: dict[str, object]


class SavedProviderDefinition(OkResponse):
    item: ProviderDefinitionResponse


@router.get(
    "", response_model=list[ProviderDefinitionResponse], response_model_exclude_unset=True,
    summary="List provider definitions",
)
def list_provider_definitions(provider_type: str):
    return service.list_definitions(provider_type)


@router.get(
    "/drivers", response_model=list[ProviderDriverResponse], response_model_exclude_unset=True,
    summary="List provider driver templates",
)
def list_provider_drivers(provider_type: str):
    return service.list_driver_templates(provider_type)


@router.post(
    "", status_code=201, response_model=SavedProviderDefinition, response_model_exclude_unset=True,
    summary="Create provider definition",
)
def create_provider_definition(body: ProviderDefinitionRequest):
    return service.save_definition(body.model_dump())


@router.put(
    "/{definition_id}", response_model=SavedProviderDefinition, response_model_exclude_unset=True,
    responses={404: {"model": ErrorDetail}}, summary="Update provider definition",
)
def save_provider_definition(definition_id: PositiveInt, body: ProviderDefinitionRequest):
    try:
        return service.save_definition({**body.model_dump(), "id": definition_id})
    except ValueError as exc:
        raise HTTPException(404, str(exc)) from exc


@router.delete(
    "/{definition_id}", response_model=OkResponse, responses={404: {"model": ErrorDetail}},
    summary="Delete provider definition",
)
def delete_provider_definition(definition_id: int):
    result = service.delete_definition(definition_id)
    if not result["ok"]:
        raise HTTPException(404, "provider definition 不存在")
    return result
