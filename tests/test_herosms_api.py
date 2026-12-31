from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from api.sms import router


def test_config_options_include_herosms_provider(client):
    resp = client.get("/api/config/options")
    assert resp.status_code == 200
    data = resp.json()
    providers = data["sms_providers"]
    hero = next(item for item in providers if item["value"] == "herosms")
    assert hero["label"] == "HeroSMS"
    assert any(field["key"] == "herosms_api_key" for field in hero["fields"])


@pytest.mark.parametrize(("provider", "driver"), [
    ("herosms", "providers.sms.herosms.HeroSmsProvider"),
    ("smsbower", "providers.sms.smsbower.SmsBowerProvider"),
])
def test_sms_provider_queries(client, monkeypatch, provider, driver):
    prefix = f"/api/providers/sms/{provider}"
    countries = [{"id": 52, "chn": "泰国", "active": 1}]
    services = [{"code": "fixture", "name": "Fixture"}]
    prices = {"52": {"fixture": {"cost": 0.2, "count": 15}}}
    monkeypatch.setattr(f"{driver}.get_countries", lambda self: countries)
    monkeypatch.setattr(f"{driver}.get_services", lambda self, country: services if country == "52" else [])
    monkeypatch.setattr(f"{driver}.get_balance", lambda self: 12.345)
    monkeypatch.setattr(f"{driver}.get_prices", lambda self, service, country: prices)

    body = {"api_key": "fixture", "country": "52", "service": "fixture"}
    for query, expected in (("balance", 12.345), ("prices", prices)):
        response = client.post(f"{prefix}/{query}", json=body)
        assert response.status_code == 200
        assert response.json() == {query: expected}

    monkeypatch.setattr(
        "app.providers.sms.ProviderSettingsRepository.resolve_runtime_settings",
        lambda self, provider_type, provider_key: {f"{provider}_api_key": "fixture"},
    )
    for query, expected in (("countries", countries), ("services", services)):
        response = client.get(f"{prefix}/{query}", params={"country": "52"})
        assert response.status_code == 200
        assert response.json() == {query: expected}


def test_sms_routes_exclude_legacy_paths_and_unsupported_providers():
    app = FastAPI()
    app.include_router(router, prefix="/api")
    with TestClient(app) as client:
        for provider in ("herosms", "smsbower"):
            for path in ("countries", "services"):
                assert client.get(f"/api/sms/{provider}/{path}").status_code == 404
            for path in ("balance", "prices", "top-countries", "best-country"):
                assert client.post(f"/api/sms/{provider}/{path}").status_code == 404
        assert client.get("/api/providers/sms/unknown/countries").status_code == 422
        assert client.post("/api/providers/sms/smsbower/top-countries").status_code == 404
        assert client.post("/api/providers/sms/smsbower/best-country").status_code == 404


def test_herosms_balance_endpoint_requires_api_key(client):
    resp = client.post("/api/providers/sms/herosms/balance", json={})

    assert resp.status_code == 400
    assert "HeroSMS API Key" in resp.json()["detail"]


def test_herosms_country_queries_filter_stock_and_return_best_details(client, monkeypatch):
    rows = [{"country": "10", "count": 0, "price": 0.1}, {"country": "52", "count": 15, "price": 0.2}]
    monkeypatch.setattr("providers.sms.herosms.HeroSmsProvider.get_top_countries", lambda self, service: rows)
    body = {"api_key": "hero-fixture", "service": "fixture", "min_stock": 10, "max_price": 0.3, "top_n": 1}
    top = client.post("/api/providers/sms/herosms/top-countries", json=body)
    assert top.status_code == 200
    assert top.json() == {"countries": [rows[1]], "service": "fixture"}
    best = client.post("/api/providers/sms/herosms/best-country", json=body)
    assert best.status_code == 200
    assert best.json() == {"country": "52", "detail": rows[1], "service": "fixture"}


def test_smsbower_prices_use_saved_settings_and_map_provider_errors(client, monkeypatch):
    def saved_settings(self, provider_type, provider_key):
        assert (provider_type, provider_key) == ("sms", "smsbower_api")
        return {"smsbower_api_key": "bower-fixture", "smsbower_service": "example", "smsbower_country": "52"}

    def get_prices(self, service, country):
        assert (self.api_key, service, country) == ("bower-fixture", "example", "52")
        raise RuntimeError("provider unavailable")

    monkeypatch.setattr("app.providers.sms.ProviderSettingsRepository.resolve_runtime_settings", saved_settings)
    monkeypatch.setattr("providers.sms.smsbower.SmsBowerProvider.get_prices", get_prices)
    response = client.post("/api/providers/sms/smsbower/prices")
    assert response.status_code == 502
    assert response.json() == {"detail": "provider unavailable"}
