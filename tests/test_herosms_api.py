from __future__ import annotations


def test_config_options_include_herosms_provider(client):
    resp = client.get("/api/config/options")
    assert resp.status_code == 200
    data = resp.json()
    providers = data["sms_providers"]
    hero = next(item for item in providers if item["value"] == "herosms")
    assert hero["label"] == "HeroSMS"
    assert any(field["key"] == "herosms_api_key" for field in hero["fields"])


def test_herosms_balance_endpoint_accepts_inline_api_key(client, monkeypatch):
    monkeypatch.setattr("providers.sms.herosms.HeroSmsProvider.get_balance", lambda self: 12.345)

    resp = client.post("/api/sms/herosms/balance", json={"api_key": "hero123"})

    assert resp.status_code == 200
    assert resp.json() == {"balance": 12.345}


def test_herosms_balance_endpoint_requires_api_key(client):
    resp = client.post("/api/sms/herosms/balance", json={})

    assert resp.status_code == 400
    assert "HeroSMS API Key" in resp.json()["detail"]


def test_herosms_country_queries_filter_stock_and_return_best_details(client, monkeypatch):
    rows = [{"country": "10", "count": 0, "price": 0.1}, {"country": "52", "count": 15, "price": 0.2}]
    monkeypatch.setattr("providers.sms.herosms.HeroSmsProvider.get_top_countries", lambda self, service: rows)
    body = {"api_key": "hero-fixture", "service": "fixture", "min_stock": 10, "max_price": 0.3, "top_n": 1}
    top = client.post("/api/sms/herosms/top-countries", json=body)
    assert top.json() == {"countries": [rows[1]], "service": "fixture"}
    best = client.post("/api/sms/herosms/best-country", json=body)
    assert best.json() == {"country": "52", "detail": rows[1], "service": "fixture"}


def test_smsbower_prices_use_saved_settings_and_map_provider_errors(client, monkeypatch):
    def saved_settings(self, provider_type, provider_key):
        assert (provider_type, provider_key) == ("sms", "smsbower_api")
        return {"smsbower_api_key": "bower-fixture", "smsbower_service": "example", "smsbower_country": "52"}

    def get_prices(self, service, country):
        assert (self.api_key, service, country) == ("bower-fixture", "example", "52")
        raise RuntimeError("provider unavailable")

    monkeypatch.setattr("infrastructure.sms_runtime.ProviderSettingsRepository.resolve_runtime_settings", saved_settings)
    monkeypatch.setattr("providers.sms.smsbower.SmsBowerProvider.get_prices", get_prices)
    response = client.post("/api/sms/smsbower/prices")
    assert response.status_code == 502
    assert response.json() == {"detail": "provider unavailable"}
