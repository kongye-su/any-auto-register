# proxy-provider-removal Specification

## Purpose

Remove the two generic, vendor-less proxy driver implementations (`api_extract` and `rotating_gateway`) and their built-in seed definitions while preserving the `BaseProxyProvider` contract and proxy service integration framework for future concrete proxy vendors.

## Requirements

### Requirement: Generic proxy driver implementations are removed
The system SHALL NOT ship `providers/proxy/api_extract.py` or `providers/proxy/rotating_gateway.py` or seed built-in `api_extract` / `rotating_gateway` proxy definitions.

#### Scenario: Built-in proxy provider list starts empty
- **WHEN** `providers` is imported and built-in definitions are seeded
- **THEN** neither `api_extract` nor `rotating_gateway` is registered under `providers.list_registered("proxy")` or seeded into `provider_definitions`

### Requirement: Dynamic proxy service framework remains extensible
`providers/proxy/base.py` (`BaseProxyProvider`), `app/providers/provider_factory.py` (`create_proxy_provider`, `get_dynamic_proxy`), `ProxyPool`, and the settings proxy framework SHALL remain intact and gracefully fall back to the static proxy pool when no dynamic proxy providers are registered or enabled.

#### Scenario: Proxy pool falls back cleanly with zero dynamic proxy drivers
- **WHEN** no dynamic proxy providers are enabled and `proxy_pool.get_next()` is called
- **THEN** `get_dynamic_proxy()` returns `None` without error and `ProxyPool` falls back to active static proxies in the `proxies` table
