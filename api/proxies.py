from __future__ import annotations

from threading import Lock
from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, StrictBool

from api.schemas import DeletedCountResponse, ErrorDetail
from app.providers.proxies import ProxiesService, ProxyBulkCreateCommand, ProxyCreateCommand

router = APIRouter(prefix="/proxies", tags=["proxies"])
service = ProxiesService()
proxy_update_lock = Lock()


class ProxyCreateRequest(BaseModel):
    url: str


class ProxyBulkCreateRequest(BaseModel):
    proxies: list[str]


class ProxyResponse(BaseModel):
    id: int
    url: str
    success_count: int
    fail_count: int
    is_active: bool
    last_checked: str | None


class ProxyBatchResponse(BaseModel):
    added: int


class ProxyActiveRequest(BaseModel):
    is_active: StrictBool


class ProxyActiveResponse(BaseModel):
    is_active: bool


class ProxyCheckResponse(BaseModel):
    message: str


@router.get("", response_model=list[ProxyResponse], summary="List proxies")
def list_proxies():
    return service.list_proxies()


@router.post("", status_code=201, response_model=ProxyResponse, responses={400: {"model": ErrorDetail}}, summary="Create proxy")
def create_proxy(body: ProxyCreateRequest):
    item = service.create_proxy(ProxyCreateCommand(url=body.url))
    if not item:
        raise HTTPException(400, "代理已存在")
    return item


@router.post("/batch", status_code=201, response_model=ProxyBatchResponse, summary="Create proxies in batch")
def bulk_create_proxies(body: ProxyBulkCreateRequest):
    return service.bulk_create_proxies(ProxyBulkCreateCommand(proxies=body.proxies))


@router.delete("", response_model=DeletedCountResponse, summary="Delete proxies")
def delete_proxies(status: Literal["invalid"] | None = None):
    if status == "invalid":
        return service.delete_invalid_proxies()
    return service.delete_all_proxies()


@router.delete("/{proxy_id}", response_model=DeletedCountResponse, responses={404: {"model": ErrorDetail}}, summary="Delete proxy")
def delete_proxy(proxy_id: int):
    result = service.delete_proxy(proxy_id)
    if not result["ok"]:
        raise HTTPException(404, "代理不存在")
    return {"ok": True, "deleted": 1}


@router.patch("/{proxy_id}", response_model=ProxyActiveResponse, responses={404: {"model": ErrorDetail}}, summary="Update proxy active state")
def update_proxy(proxy_id: int, body: ProxyActiveRequest):
    with proxy_update_lock:
        proxy = next((item for item in service.list_proxies() if item["id"] == proxy_id), None)
        if proxy is None:
            raise HTTPException(404, "代理不存在")
        if proxy["is_active"] != body.is_active:
            service.toggle_proxy(proxy_id)
    return {"is_active": body.is_active}


@router.post("/checks", status_code=202, response_model=ProxyCheckResponse, summary="Start proxy checks")
def check_proxies():
    return service.trigger_check()
