# mailbox-provider-refinement Specification

## Purpose

Refine `providers/mailbox/` contracts and upper-layer boundaries so fallback eligibility is declared by each mailbox driver and Instant Mail dynamic domain discovery has a single source of truth inside the driver rather than being duplicated in the HTTP API layer.

## Requirements

### Requirement: Declarative mailbox fallback eligibility
`BaseMailbox` SHALL declare a class-level boolean attribute `supports_fallback = True`, and drivers that cannot safely generate distinct mailboxes for automatic fallback (such as `LaoudoMailbox`) SHALL override `supports_fallback = False`. Mailbox factory fallback assembly SHALL filter candidates using this attribute rather than hardcoding driver names.

#### Scenario: Driver opting out of automatic fallback is excluded
- **WHEN** `create_mailbox()` builds the fallback candidate list from enabled mailbox providers
- **THEN** any enabled driver whose class declares `supports_fallback = False` (such as `LaoudoMailbox`) is excluded unless explicitly selected as the primary provider, with no hardcoded `"laoudo_api"` check in `provider_factory.py`

### Requirement: Single source of truth for Instant Mail domain options
`InstantMailMailbox` SHALL own both the static backend domain list and dynamic `temp-mail.io` domain retrieval for settings dropdown options, and `api/provider_settings.py` SHALL delegate `/instant-mail-domains` through `app/providers/provider_settings.py` without performing direct upstream HTTP requests or duplicating static domain lists.

#### Scenario: Fetching Instant Mail domain options via API
- **WHEN** a client requests `GET /api/provider-settings/instant-mail-domains`
- **THEN** `api/provider_settings.py` calls `ProviderSettingsService`, which resolves `instant_mail_api` via `providers.get_provider_class` and returns the formatted `{value, label}` options from `InstantMailMailbox`, mapping upstream errors to HTTP 502

### Requirement: Unified default polling for wait_for_code and wait_for_link
`BaseMailbox` SHALL provide default implementations of `wait_for_code` and `wait_for_link` built on a shared polling loop with consistent `before_ids` deduplication, `keyword=""` default filtering, 6-digit code extraction regex, `extract_verification_link` matching, polling interval, and `TimeoutError` reporting. Concrete mailbox drivers SHALL reuse this base polling via message-fetching hooks rather than duplicating polling loops.

#### Scenario: Extracting code or link through base default polling
- **WHEN** a mailbox driver implements the message-fetching hook and a caller invokes `wait_for_code` or `wait_for_link` with `before_ids`
- **THEN** `BaseMailbox` skips IDs in `before_ids`, applies case-insensitive `keyword` filtering when provided, extracts the matching verification code or link from newly arrived messages, and raises `TimeoutError` on expiration with uniform behavior across drivers

### Requirement: Standardized post-registration mailbox event hook
`BaseMailbox` SHALL expose an optional hook `on_registration_event(account, event) -> list[str]` (defaulting to `[]`), `FallbackMailbox` SHALL delegate it internally to the resolved child provider, and `OutlookEmailMailbox` SHALL handle tagging through this hook so `app/providers/provider_factory.py` never inspects private `_resolve_mailbox` or `hasattr` for driver-specific tagging methods.

#### Scenario: Tagging Outlook mailbox through FallbackMailbox without private reflection
- **WHEN** `mark_outlook_mailbox_event` runs with a `FallbackMailbox` wrapping an `OutlookEmailMailbox`
- **THEN** it invokes `on_registration_event(mailbox_account, event)` directly on the mailbox instance, `FallbackMailbox` delegates internally to `OutlookEmailMailbox`, and the registration success tags are applied without accessing `_resolve_mailbox` from outside
