# account-data-model Specification

## Purpose

Defines the normalized relational account data model, on-demand child state/credential/subscription/resource storage, code-declared platform capabilities, foreign-keyed provider settings, and region-free proxy pool behavior.

## Requirements

### Requirement: Static Account Archive and Classification
The system SHALL persist every account in `accounts` with static identity fields (`id`, `platform`, `email`, `password`, `account_type`, `extra_json`, `created_at`) and classify each account as `account_only` or `with_credentials`. Platform-specific runtime attributes SHALL be stored in `extra_json`, and optional child records SHALL only be written when corresponding data is present.

#### Scenario: Saving an account without credentials or status data
- **WHEN** an account is saved with only `platform`, `email`, and `password`
- **THEN** the system persists a row in `accounts` with `account_type` set to `account_only` and creates no rows in `account_states`, `account_subscriptions`, `account_credentials`, or `account_oauth_credentials`

#### Scenario: Saving an account with credentials and subscription details
- **WHEN** an account is saved with non-OAuth credentials, OAuth tokens, subscription metadata, platform attributes, and a transient `cashier_url`
- **THEN** the system sets `account_type` to `with_credentials`, stores platform attributes in `accounts.extra_json`, persists child rows in `account_credentials`, `account_oauth_credentials`, and `account_subscriptions`, and drops `cashier_url` without persisting it

### Requirement: Orthogonal Account, Subscription, Credential, and OAuth States
The system SHALL maintain `account_states`, `account_subscriptions`, `account_credentials`, and `account_oauth_credentials` as `1:0..1` child tables linked to `accounts.id` with cascading deletes, and SHALL NOT allow updates to one status dimension to overwrite another. Legacy `account_overviews` storage SHALL NOT exist.

#### Scenario: Updating account state preserves credential and OAuth statuses
- **WHEN** an account has existing `account_credentials.status`, `account_oauth_credentials.status`, and `account_subscriptions.subscription_status`, and its `account_states.account_status` is updated
- **THEN** `account_states` reflects the new account status while `account_credentials.status`, `account_oauth_credentials.status`, and `account_subscriptions.subscription_status` remain unchanged

#### Scenario: Deleting an account cascades to all child records
- **WHEN** an account row is deleted from `accounts`
- **THEN** all associated rows in `account_states`, `account_subscriptions`, `account_credentials`, `account_oauth_credentials`, and `account_provider_resources` are automatically removed by foreign-key cascade, and inserting an orphan child row fails with an integrity error

#### Scenario: Recording an account validity check result
- **WHEN** an account validity check completes with validity status and subscription overview data
- **THEN** the system records `account_status` and `checked_at` in `account_states` (storing `actual_email` only when it differs from `accounts.email`) and upserts subscription status, plan, and display usage fields into `account_subscriptions`

### Requirement: Consolidated External Provider Resources
The system SHALL store external provider resources bound to an account in a single `1:0..N` `account_provider_resources` table keyed by `provider_type` and `provider_key` with per-resource `credentials_json`, replacing legacy `provider_accounts` and `provider_resources` tables.

#### Scenario: Persisting and reading an account mailbox resource
- **WHEN** an account is saved with a mailbox provider resource containing `provider_type`, `provider_key`, `resource_id`, `resource_value`, and resource-specific credentials
- **THEN** the system stores the record in `account_provider_resources` linked to `accounts.id` and returns it through account read/export payloads without duplicating global provider settings

### Requirement: Code-Declared Platform Capabilities
The system SHALL resolve platform capabilities (`supported_executors`, `supported_identity_modes`, `supported_oauth_providers`, `capabilities`) solely from platform plugin declarations and SHALL NOT persist `platform_capability_overrides` or expose capability override API endpoints.

#### Scenario: Inspecting platform capabilities and routes
- **WHEN** platform metadata and HTTP routes are loaded at runtime
- **THEN** all registered platforms (including `anything`, `blink`, `cerebras`, `openblocklabs`, `tavily`, and `trae`) declare their capability lists in code, and no `/capabilities` override route or `platform_capability_overrides` table exists

### Requirement: Foreign-Keyed Provider Definitions and Auth Separation
The system SHALL link `provider_settings` to `provider_definitions` via a `1:0..1` `definition_id` primary foreign key with `ON DELETE CASCADE`, omit deprecated definition/setting auth-mode columns (`enabled`, `auth_modes_json`, `default_auth_mode`, `auth_mode`), and classify built-in credential fields (`yescaptcha_key`, `twocaptcha_key`, `sms_activate_api_key`) under `category: "auth"` so sensitive values are stored in `auth_json`.

#### Scenario: Deleting a provider definition cascades its setting
- **WHEN** a row in `provider_definitions` that has an associated `provider_settings` row is deleted
- **THEN** the linked `provider_settings` row is automatically deleted via `ON DELETE CASCADE`

#### Scenario: Built-in secret fields are categorized as auth
- **WHEN** built-in provider definitions are initialized
- **THEN** `yescaptcha_key`, `twocaptcha_key`, and `sms_activate_api_key` carry `"category": "auth"` so their saved values are isolated in `provider_settings.auth_json`

### Requirement: Region-Free Proxy Pool
The system SHALL store proxy pool entries in `proxies` without a `region` column and SHALL select proxies without region filtering across API endpoints, proxy pool scheduling, platform checks, and frontend proxy management.

#### Scenario: Inspecting proxy schema and API
- **WHEN** the proxy schema is initialized and proxy endpoints are queried
- **THEN** the `proxies` table contains only `id`, `url`, `success_count`, `fail_count`, `is_active`, and `last_checked`, and proxy retrieval operates without region filters
