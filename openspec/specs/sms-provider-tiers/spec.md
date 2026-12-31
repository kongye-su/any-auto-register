# sms-provider-tiers Specification

## Purpose

Separate SMS provider contracts into two tiers: a minimal verification tier for core number rental and code retrieval, and a managed tier (`ManagedSmsProvider`) that additionally supports settings-page status inspection (balance, countries, services, prices, and country ranking).

## Requirements

### Requirement: Minimal basic SMS provider contract
A basic SMS provider SHALL only be required to implement number rental (`get_number`), verification code retrieval (`get_code`), and activation cancellation (`cancel`), and SHALL NOT be forced to expose settings-page catalog or pricing query methods.

#### Scenario: Basic provider participates in registration flow
- **WHEN** a registration task uses a basic SMS provider (such as `SmsActivateProvider`)
- **THEN** the provider rents a number, retrieves a code, and cancels or completes the activation through the base contract without implementing directory or pricing methods

### Requirement: Managed SMS provider contract for settings-page inspection
An SMS provider that supports settings-page status display and dynamic option loading SHALL inherit `ManagedSmsProvider` (a subclass of `BaseSmsProvider`) and expose `api_key`, `default_service`, `default_country`, balance lookup, country/service listings, pricing, and optimal-country queries.

#### Scenario: Managed providers expose status and catalog endpoints
- **WHEN** the settings page queries balance, countries, services, or prices for `herosms` or `smsbower`
- **THEN** the SMS service resolves a `ManagedSmsProvider` instance and returns the upstream balance, catalog, or pricing data

#### Scenario: Non-managed provider is rejected by settings status queries
- **WHEN** the SMS settings service receives a provider that implements only `BaseSmsProvider` and not `ManagedSmsProvider`
- **THEN** the service raises a clear error indicating the provider does not support settings-page status queries instead of failing with an unexpected attribute or `NotImplementedError`
