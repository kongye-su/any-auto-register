# Tasks

## 1. Remove Local Microsoft Mailbox Pool Implementation

- [ ] 1.1 Delete `core/local_ms_mailbox.py` and `providers/mailbox/local_ms_pool.py`, and verify no remaining imports reference `core.local_ms_mailbox` or `LocalMicrosoftMailboxPool`
- [ ] 1.2 Remove `_create_local_ms_pool` and the `local_ms_pool` / `local_ms` entries from `MAILBOX_FACTORY_REGISTRY` in `core/base_mailbox.py`, and verify calling `create_mailbox("local_ms_pool")` raises a clear error
- [ ] 1.3 Remove the `local_ms_pool` entry from `_BUILTIN_DEFINITIONS` in `infrastructure/provider_definitions_repository.py`, and verify `ProviderDefinitionsRepository().list_by_type("mailbox")` excludes `local_ms_pool` on a fresh DB

## 2. Clean Up Platform References and Regression Checks

- [ ] 2.1 Update `platforms/github/plugin.py` `_browser_preflight` to check and recommend only `outlook_email_api` (removing `local_ms_pool`), and verify existing GitHub tests pass
- [ ] 2.2 Run a codebase search confirming zero remaining references to `local_ms_pool` / `local_ms_mailbox` / `LocalMicrosoftMailbox`, and run `pytest` to verify the full backend test suite passes
