from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from api.schemas import ErrorDetail
from app.providers.sms import MissingSmsApiKey, SmsService

router = APIRouter(prefix="/providers/sms", tags=["sms"])
service = SmsService()
SmsProviderKey = Literal["herosms", "smsbower"]
QUERY_ERRORS = {400: {"model": ErrorDetail}, 502: {"model": ErrorDetail}}


class SmsQueryRequest(BaseModel):
    api_key: str = ""
    service: str = ""
    country: str = ""
    proxy: str = ""


class HeroSmsBestCountryRequest(BaseModel):
    api_key: str = ""
    service: str = ""
    proxy: str = ""
    min_stock: int = 20
    max_price: float = 0
    top_n: int = 10


class SmsCountry(BaseModel, extra="allow"):
    id: int | str
    eng: str | None = None
    chn: str | None = None
    name: str | None = None


class SmsCountriesResponse(BaseModel):
    countries: list[SmsCountry]


class SmsServiceOption(BaseModel, extra="allow"):
    code: str
    name: str | None = None


class SmsServicesResponse(BaseModel):
    services: list[SmsServiceOption]


class SmsBalanceResponse(BaseModel):
    balance: float


class SmsPrice(BaseModel, extra="allow"):
    cost: float | str | None = None
    price: float | str | None = None
    count: int | str | None = None


class SmsPricesResponse(BaseModel):
    prices: dict[str, dict[str, SmsPrice]]


class HeroSmsCountryOffer(BaseModel):
    country: str
    name: str | None = None
    count: int
    price: float


class HeroSmsTopCountriesResponse(BaseModel):
    countries: list[HeroSmsCountryOffer]
    service: str


class HeroSmsBestCountryResponse(BaseModel):
    country: str | None
    detail: HeroSmsCountryOffer | None
    service: str


def _query(operation, *args, **kwargs) -> dict:
    try:
        return operation(*args, **kwargs)
    except MissingSmsApiKey as exc:
        raise HTTPException(400, str(exc)) from exc
    except Exception as exc:
        raise HTTPException(502, str(exc)) from exc


@router.get(
    "/{provider_key}/countries", response_model=SmsCountriesResponse, response_model_exclude_unset=True,
    responses={502: {"model": ErrorDetail}}, summary="List SMS provider countries",
)
def sms_countries(provider_key: SmsProviderKey):
    return _query(service.countries, provider_key)


@router.get(
    "/{provider_key}/services", response_model=SmsServicesResponse, response_model_exclude_unset=True,
    responses={502: {"model": ErrorDetail}}, summary="List SMS provider services",
)
def sms_services(provider_key: SmsProviderKey, country: str = ""):
    return _query(service.services, provider_key, country)


@router.post(
    "/{provider_key}/balance", response_model=SmsBalanceResponse, responses=QUERY_ERRORS,
    summary="Query SMS provider balance",
)
def sms_balance(provider_key: SmsProviderKey, body: SmsQueryRequest | None = None):
    return _query(service.balance, provider_key, **(body or SmsQueryRequest()).model_dump())


@router.post(
    "/{provider_key}/prices", response_model=SmsPricesResponse, response_model_exclude_unset=True,
    responses=QUERY_ERRORS, summary="Query SMS provider prices",
)
def sms_prices(provider_key: SmsProviderKey, body: SmsQueryRequest | None = None):
    return _query(service.prices, provider_key, **(body or SmsQueryRequest()).model_dump())


@router.post(
    "/herosms/top-countries", response_model=HeroSmsTopCountriesResponse, response_model_exclude_unset=True,
    responses=QUERY_ERRORS, summary="List top HeroSMS countries by price and stock",
)
def herosms_top_countries(body: HeroSmsBestCountryRequest | None = None):
    body = body or HeroSmsBestCountryRequest()
    return _query(service.top_countries, api_key=body.api_key, service=body.service, proxy=body.proxy, top_n=body.top_n)


@router.post(
    "/herosms/best-country", response_model=HeroSmsBestCountryResponse, response_model_exclude_unset=True,
    responses=QUERY_ERRORS, summary="Find the best HeroSMS country for a service",
)
def herosms_best_country(body: HeroSmsBestCountryRequest | None = None):
    body = body or HeroSmsBestCountryRequest()
    return _query(
        service.best_country, api_key=body.api_key, service=body.service, proxy=body.proxy,
        min_stock=body.min_stock, max_price=body.max_price,
    )
