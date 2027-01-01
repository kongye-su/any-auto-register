from typing import Generic, TypeVar

from pydantic import BaseModel, Field

T = TypeVar("T")


class OkResponse(BaseModel):
    ok: bool = Field(default=True, description="操作是否成功")


class DeletedCountResponse(OkResponse):
    deleted: int = Field(description="实际删除的记录数")


class ErrorDetail(BaseModel):
    detail: str = Field(description="错误详情说明")


class V1ErrorResponse(BaseModel):
    code: str = Field(description="机器可读的错误码（如 BAD_REQUEST、INVALID_API_KEY、HANDLE_NOT_FOUND）")
    message: str = Field(description="人类可读的错误提示信息")
    request_id: str = Field(description="本次请求的唯一追踪 ID（对应响应头 X-Request-Id）")


class PaginatedResponse(BaseModel, Generic[T]):
    items: list[T] = Field(description="当前页数据列表")
    total: int = Field(description="符合条件的总记录数")
    page: int = Field(description="当前页码（从 1 开始）")
    page_size: int = Field(description="每页返回条数")
