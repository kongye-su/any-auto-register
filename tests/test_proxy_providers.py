"""Dynamic proxy provider unit tests."""
from __future__ import annotations

from sqlmodel import Session

from app.providers.provider_factory import create_proxy_provider, get_dynamic_proxy
from app.providers.proxy_pool import ProxyPool
from db.database import ProxyModel, engine
from db.provider_definitions_repository import ProviderDefinitionsRepository
from db.provider_settings_repository import ProviderSettingsRepository
import providers
from providers import list_registered
from providers.proxy.base import BaseProxyProvider


class FixtureProxyProvider(BaseProxyProvider):
    def __init__(self, proxy: str | None):
        self.proxy = proxy

    @classmethod
    def from_config(cls, config: dict) -> "FixtureProxyProvider":
        return cls(config.get("proxy_url"))

    def get_proxy(self) -> str | None:
        return self.proxy


def test_removed_proxy_drivers_are_not_registered_or_seeded():
    assert list_registered("proxy") == {}

    ProviderDefinitionsRepository().ensure_seeded()
    keys = {item.provider_key for item in ProviderDefinitionsRepository().list_by_type("proxy")}
    assert not {"api_extract", "rotating_gateway"} & keys


def test_proxy_factory_supports_registered_provider_and_dynamic_settings(monkeypatch):
    monkeypatch.setitem(providers._registry["proxy"], "test_proxy", FixtureProxyProvider)
    definition = ProviderDefinitionsRepository().save(
        definition_id=None, provider_type="proxy", provider_key="test-proxy",
        label="Test proxy", description="", driver_type="test_proxy",
    )
    settings = ProviderSettingsRepository()
    settings.save(
        definition_id=definition.id, display_name="Test proxy", is_default=True,
        enabled=True, config={"proxy_url": "http://dynamic.example.test:8080"}, auth={},
    )

    provider = create_proxy_provider("test-proxy", {"proxy_url": "http://override.example.test:8080"})
    assert isinstance(provider, FixtureProxyProvider)
    assert provider.get_proxy() == "http://override.example.test:8080"
    assert get_dynamic_proxy() == "http://dynamic.example.test:8080"


def test_no_dynamic_proxy_falls_back_to_static_proxy_pool():
    with Session(engine) as session:
        session.add(ProxyModel(url="http://static.example.test:8080", is_active=True))
        session.commit()

    assert get_dynamic_proxy() is None
    assert ProxyPool(get_dynamic_proxy).get_next() == "http://static.example.test:8080"
