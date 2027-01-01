from __future__ import annotations

from threading import Lock
from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field, StrictBool

from api.schemas import DeletedCountResponse, ErrorDetail
from app.providers.proxies import ProxiesService, ProxyBulkCreateCommand, ProxyCreateCommand

router = APIRouter(prefix="/proxies", tags=["proxies"])
service = ProxiesService()
proxy_update_lock = Lock()


class ProxyCreateRequest(BaseModel):
    url: str = Field(description="代理地址（如 http://user:pass@host:port 或 socks5://...）")


class ProxyBulkCreateRequest(BaseModel):
    proxies: list[str] = Field(description="批量导入的代理地址列表")


class ProxyResponse(BaseModel):
    id: int = Field(description="代理 ID")
    url: str = Field(description="代理地址")
    success_count: int = Field(description="历史成功次数")
    fail_count: int = Field(description="历史失败次数")
    is_active: bool = Field(description="当前是否启用")
    last_checked: str | None = Field(description="最近检测时间")


class ProxyBatchResponse(BaseModel):
    added: int = Field(description="实际新增入库的代理条数")


class ProxyActiveRequest(BaseModel):
    is_active: StrictBool = Field(description="目标启用状态（幂等设置 true/false）")


class ProxyActiveResponse(BaseModel):
    is_active: bool = Field(description="更新后的启用状态")


class ProxyCheckResponse(BaseModel):
    message: str = Field(description="异步检测触发反馈消息")


@router.get("", response_model=list[ProxyResponse], summary="获取静态代理池列表")
def list_proxies():
    return service.list_proxies()


@router.post("", status_code=201, response_model=ProxyResponse, responses={400: {"model": ErrorDetail}}, summary="新增单个静态代理")
def create_proxy(body: ProxyCreateRequest):
    item = service.create_proxy(ProxyCreateCommand(url=body.url))
    if not item:
        raise HTTPException(400, "代理已存在")
    return item


@router.post("/batch", status_code=201, response_model=ProxyBatchResponse, summary="批量导入静态代理")
def bulk_create_proxies(body: ProxyBulkCreateRequest):
    return service.bulk_create_proxies(ProxyBulkCreateCommand(proxies=body.proxies))


@router.delete("", response_model=DeletedCountResponse, summary="清空代理池或删除无效代理")
def delete_proxies(status: Literal["invalid"] | None = None):
    """不传 `status` 时清空全部代理；传 `status=invalid` 时仅删除无效代理。"""
    if status == "invalid":
        return service.delete_invalid_proxies()
    return service.delete_all_proxies()


@router.delete("/{proxy_id}", response_model=DeletedCountResponse, responses={404: {"model": ErrorDetail}}, summary="删除单个静态代理")
def delete_proxy(proxy_id: int):
    result = service.delete_proxy(proxy_id)
    if not result["ok"]:
        raise HTTPException(404, "代理不存在")
    return {"ok": True, "deleted": 1}


@router.patch("/{proxy_id}", response_model=ProxyActiveResponse, responses={404: {"model": ErrorDetail}}, summary="幂等更新代理启用状态")
def update_proxy(proxy_id: int, body: ProxyActiveRequest):
    with proxy_update_lock:
        proxy = next((item for item in service.list_proxies() if item["id"] == proxy_id), None)
        if proxy is None:
            raise HTTPException(404, "代理不存在")
        if proxy["is_active"] != body.is_active:
            service.toggle_proxy(proxy_id)
    return {"is_active": body.is_active}


@router.post("/checks", status_code=202, response_model=ProxyCheckResponse, summary="提交代理池连通性检测任务")
def check_proxies():
    return service.trigger_check()
