from typing import Generic, TypeVar

from pydantic import BaseModel

T = TypeVar("T")


class OkResponse(BaseModel):
    ok: bool = True


class DeletedCountResponse(OkResponse):
    deleted: int


class ErrorDetail(BaseModel):
    detail: str


class V1ErrorResponse(BaseModel):
    code: str
    message: str
    request_id: str


class PaginatedResponse(BaseModel, Generic[T]):
    items: list[T]
    total: int
    page: int
    page_size: int
