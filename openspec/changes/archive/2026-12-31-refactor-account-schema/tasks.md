# Tasks

## 1. Account Domain Schema & Cascade Constraints

- [x] 1.1 Rebuild `db/database.py` with `accounts`, `account_states`, `account_subscriptions`, `account_credentials`, `account_oauth_credentials`, and `account_provider_resources`, enable SQLite `PRAGMA foreign_keys=ON` with `ON DELETE CASCADE`, remove `account_overviews` / `provider_accounts` / `provider_resources`, and verify with `pytest tests/test_account_schema.py`
- [x] 1.2 Update `save_account`, `db/accounts_repository.py`, `db/account_oauth_repository.py`, `db/account_display.py`, and `db/platform_accounts.py` for on-demand child writes, orthogonal status updates, and dropping `cashier_url`, and verify with `pytest tests/test_account_refactor_contract.py`

## 2. Accounts Application, API, Check, Import/Export & Frontend

- [x] 2.1 Align `app/accounts/accounts.py`, `app/accounts/account_checks.py`, `app/accounts/account_exports.py`, `app/accounts/account_imports.py`, `app/accounts/grok_oauth.py`, `app/tasks/task_handlers/account_check.py`, `api/accounts.py`, and `api/stats.py` with the new account schema and orthogonal status filters, and verify with `pytest tests/test_api_accounts.py tests/test_api_account_checks.py tests/test_api_account_imports.py tests/test_account_check_contract.py`
- [x] 2.2 Update `frontend/src/pages/Accounts.tsx` and account frontend helpers/tests to read and edit the normalized account, state, subscription, credential, OAuth, and `provider_resources` structures, and verify frontend lint/build/tests pass

## 3. Code-Declared Platform Capabilities

- [x] 3.1 Declare `supported_executors`, `supported_identity_modes`, `supported_oauth_providers`, and `capabilities` on `anything`, `blink`, `cerebras`, `openblocklabs`, `tavily`, and `trae` plugins, remove `platform_capability_overrides` model/repository/service/API and frontend override UI, and verify with `pytest tests/test_account_refactor_contract.py tests/test_api_platforms.py`

## 4. Provider Definitions, Settings & Proxy Pool Cleanup

- [x] 4.1 Remove deprecated columns from `provider_definitions` and `provider_settings`, migrate `provider_settings` to `definition_id` `PK/FK` with `ON DELETE CASCADE`, mark `yescaptcha_key`, `twocaptcha_key`, and `sms_activate_api_key` with `"category": "auth"`, and verify with `pytest tests/test_account_schema.py tests/test_provider_field_defaults.py tests/test_provider_settings_startup.py`
- [x] 4.2 Remove `proxies.region` and region-based proxy filtering across `db/database.py`, `db/proxies_repository.py`, `app/providers/proxy_pool.py`, `app/providers/proxies.py`, `api/proxies.py`, `api/stats.py`, `platforms/chatgpt/plugin.py`, and `frontend/src/pages/Proxies.tsx`, and verify with `pytest tests/test_account_schema.py tests/test_api_proxies.py`

## Workflow follow-up

- Archive the change (`openspec-archive-change`) once reviewed to sync `account-data-model` into `openspec/specs/`.
- Track splitting `check_valid` into separate account login checks vs credential/OAuth probes in a follow-up change if needed.
