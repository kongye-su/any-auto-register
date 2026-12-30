from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from app.providers.sms import MissingSmsApiKey, SmsService

router = APIRouter(prefix="/sms", tags=["sms"])
service = SmsService()


class HeroSmsQueryRequest(BaseModel):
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


def _query(operation, *args, **kwargs) -> dict:
    try:
        return operation(*args, **kwargs)
    except MissingSmsApiKey as exc:
        raise HTTPException(400, str(exc)) from exc
    except Exception as exc:
        raise HTTPException(502, str(exc)) from exc


@router.get("/herosms/countries")
def herosms_countries():
    return _query(service.countries, "herosms")


@router.get("/herosms/services")
def herosms_services(country: str = ""):
    return _query(service.services, "herosms", country)


@router.post("/herosms/balance")
def herosms_balance(body: HeroSmsQueryRequest | None = None):
    return _query(service.balance, "herosms", **(body or HeroSmsQueryRequest()).model_dump())


@router.post("/herosms/prices")
def herosms_prices(body: HeroSmsQueryRequest | None = None):
    return _query(service.prices, "herosms", **(body or HeroSmsQueryRequest()).model_dump())


@router.post("/herosms/top-countries")
def herosms_top_countries(body: HeroSmsBestCountryRequest | None = None):
    body = body or HeroSmsBestCountryRequest()
    return _query(service.top_countries, api_key=body.api_key, service=body.service, proxy=body.proxy, top_n=body.top_n)


@router.post("/herosms/best-country")
def herosms_best_country(body: HeroSmsBestCountryRequest | None = None):
    body = body or HeroSmsBestCountryRequest()
    return _query(
        service.best_country, api_key=body.api_key, service=body.service, proxy=body.proxy,
        min_stock=body.min_stock, max_price=body.max_price,
    )


@router.get("/smsbower/countries")
def smsbower_countries():
    return _query(service.countries, "smsbower")


@router.get("/smsbower/services")
def smsbower_services(country: str = ""):
    return _query(service.services, "smsbower", country)


@router.post("/smsbower/balance")
def smsbower_balance(body: HeroSmsQueryRequest | None = None):
    return _query(service.balance, "smsbower", **(body or HeroSmsQueryRequest()).model_dump())


@router.post("/smsbower/prices")
def smsbower_prices(body: HeroSmsQueryRequest | None = None):
    return _query(service.prices, "smsbower", **(body or HeroSmsQueryRequest()).model_dump())
