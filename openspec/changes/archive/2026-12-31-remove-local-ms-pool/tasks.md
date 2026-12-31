# Tasks

## 1. Remove Local Microsoft Mailbox Pool Implementation

- [x] 1.1 Delete `providers/mailbox/local_ms_pool.py` and verify `providers.list_registered("mailbox")` excludes `local_ms_pool` with no remaining imports or references to `LocalMicrosoftMailbox`
- [x] 1.2 Remove the `local_ms_pool` entry from `_BUILTIN_DEFINITIONS` in `db/provider_definitions_repository.py`, and verify `ProviderDefinitionsRepository().list_by_type("mailbox")` and `/api/config/options` exclude `local_ms_pool` on a fresh DB

## 2. Clean Up Platform References and Regression Checks

- [x] 2.1 Update `platforms/github/plugin.py` `_browser_preflight` to check and recommend only `outlook_email_api` (removing `local_ms_pool`), and verify regression tests cover the removal
- [x] 2.2 Run a codebase search confirming zero remaining references to `local_ms_pool` / `local_ms_mailbox` / `LocalMicrosoftMailbox` / `xinlan`, and run `pytest` to verify the full backend test suite passes
