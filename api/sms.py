from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from api.schemas import ErrorDetail
from app.providers.sms import MissingSmsApiKey, SmsService

router = APIRouter(prefix="/providers/sms", tags=["sms"])
service = SmsService()
SmsProviderKey = Literal["herosms", "smsbower"]
QUERY_ERRORS = {400: {"model": ErrorDetail}, 502: {"model": ErrorDetail}}


class SmsQueryRequest(BaseModel):
    api_key: str = Field(default="", description="供应商 API Key（留空则使用已保存配置）")
    service: str = Field(default="", description="目标业务代码")
    country: str = Field(default="", description="目标国家代码")
    proxy: str = Field(default="", description="请求使用的代理地址")


class HeroSmsBestCountryRequest(BaseModel):
    api_key: str = Field(default="", description="HeroSMS API Key（留空则使用已保存配置）")
    service: str = Field(default="", description="目标业务代码")
    proxy: str = Field(default="", description="请求使用的代理地址")
    min_stock: int = Field(default=20, description="最低可用库存阈值")
    max_price: float = Field(default=0, description="最高单价上限（0 表示不限制）")
    top_n: int = Field(default=10, description="返回前 N 个最优国家")


class SmsCountry(BaseModel, extra="allow"):
    id: int | str = Field(description="国家编号")
    eng: str | None = Field(default=None, description="英文名称")
    chn: str | None = Field(default=None, description="中文名称")
    name: str | None = Field(default=None, description="展示名称")


class SmsCountriesResponse(BaseModel):
    countries: list[SmsCountry] = Field(description="支持的国家列表")


class SmsServiceOption(BaseModel, extra="allow"):
    code: str = Field(description="业务代码")
    name: str | None = Field(default=None, description="业务名称")


class SmsServicesResponse(BaseModel):
    services: list[SmsServiceOption] = Field(description="支持的接码业务列表")


class SmsBalanceResponse(BaseModel):
    balance: float = Field(description="账户当前余额")


class SmsPrice(BaseModel, extra="allow"):
    cost: float | str | None = Field(default=None, description="价格（cost 字段）")
    price: float | str | None = Field(default=None, description="价格（price 字段）")
    count: int | str | None = Field(default=None, description="可用库存数量")


class SmsPricesResponse(BaseModel):
    prices: dict[str, dict[str, SmsPrice]] = Field(description="按国家与业务组织的报价表")


class HeroSmsCountryOffer(BaseModel):
    country: str = Field(description="国家代码")
    name: str | None = Field(default=None, description="国家名称")
    count: int = Field(description="当前库存数量")
    price: float = Field(description="单价")


class HeroSmsTopCountriesResponse(BaseModel):
    countries: list[HeroSmsCountryOffer] = Field(description="按性价比排序的国家报价列表")
    service: str = Field(description="查询的业务代码")


class HeroSmsBestCountryResponse(BaseModel):
    country: str | None = Field(description="推荐的最优国家代码（无匹配时为 null）")
    detail: HeroSmsCountryOffer | None = Field(description="最优国家报价详情")
    service: str = Field(description="查询的业务代码")


def _query(operation, *args, **kwargs) -> dict:
    try:
        return operation(*args, **kwargs)
    except MissingSmsApiKey as exc:
        raise HTTPException(400, str(exc)) from exc
    except Exception as exc:
        raise HTTPException(502, str(exc)) from exc


@router.get(
    "/{provider_key}/countries", response_model=SmsCountriesResponse, response_model_exclude_unset=True,
    responses={502: {"model": ErrorDetail}}, summary="获取接码供应商支持的国家列表",
)
def sms_countries(provider_key: SmsProviderKey):
    return _query(service.countries, provider_key)


@router.get(
    "/{provider_key}/services", response_model=SmsServicesResponse, response_model_exclude_unset=True,
    responses={502: {"model": ErrorDetail}}, summary="获取接码供应商支持的业务列表",
)
def sms_services(provider_key: SmsProviderKey, country: str = ""):
    return _query(service.services, provider_key, country)


@router.post(
    "/{provider_key}/balance", response_model=SmsBalanceResponse, responses=QUERY_ERRORS,
    summary="查询接码供应商账户余额",
)
def sms_balance(provider_key: SmsProviderKey, body: SmsQueryRequest | None = None):
    return _query(service.balance, provider_key, **(body or SmsQueryRequest()).model_dump())


@router.post(
    "/{provider_key}/prices", response_model=SmsPricesResponse, response_model_exclude_unset=True,
    responses=QUERY_ERRORS, summary="查询接码供应商实时价格与库存",
)
def sms_prices(provider_key: SmsProviderKey, body: SmsQueryRequest | None = None):
    return _query(service.prices, provider_key, **(body or SmsQueryRequest()).model_dump())


@router.post(
    "/herosms/top-countries", response_model=HeroSmsTopCountriesResponse, response_model_exclude_unset=True,
    responses=QUERY_ERRORS, summary="查询 HeroSMS 性价比排名前列国家",
)
def herosms_top_countries(body: HeroSmsBestCountryRequest | None = None):
    body = body or HeroSmsBestCountryRequest()
    return _query(service.top_countries, api_key=body.api_key, service=body.service, proxy=body.proxy, top_n=body.top_n)


@router.post(
    "/herosms/best-country", response_model=HeroSmsBestCountryResponse, response_model_exclude_unset=True,
    responses=QUERY_ERRORS, summary="筛选 HeroSMS 指定业务的最优国家",
)
def herosms_best_country(body: HeroSmsBestCountryRequest | None = None):
    body = body or HeroSmsBestCountryRequest()
    return _query(
        service.best_country, api_key=body.api_key, service=body.service, proxy=body.proxy,
        min_stock=body.min_stock, max_price=body.max_price,
    )
