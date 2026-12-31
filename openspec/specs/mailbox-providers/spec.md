# mailbox-providers Specification

## Purpose

Defines the supported built-in mailbox provider catalog and platform preflight hint behavior after completely removing the local Microsoft mailbox pool provider (`local_ms_pool`) without backward-compatibility shims.

## Requirements

### Requirement: Built-in mailbox catalog excludes local Microsoft mailbox pool
The system SHALL NOT register `local_ms_pool` as a mailbox driver or include `local_ms_pool` in the built-in mailbox provider catalog returned by provider definition seeding or configuration options APIs.

#### Scenario: Listing mailbox provider definitions and registered drivers
- **WHEN** the application initializes built-in provider definitions and discovers mailbox drivers
- **THEN** neither the registered mailbox drivers nor the seeded mailbox provider catalog SHALL contain `local_ms_pool`

### Requirement: GitHub preflight hint references only supported Outlook pool provider
The GitHub browser registration preflight log SHALL NOT recommend the removed `local_ms_pool` provider.

#### Scenario: Running GitHub browser preflight with non-recommended mailbox provider
- **WHEN** GitHub browser registration preflight runs with a `mail_provider` other than `outlook_email_api`
- **THEN** the risk tip message SHALL recommend `outlook_email_api` without referencing `local_ms_pool`
