# Spec Delta

## Purpose

Defines the supported built-in mailbox provider catalog and factory resolution behavior after removing the local Microsoft mailbox pool provider (`local_ms_pool`).

## ADDED Requirements

### Requirement: Built-in mailbox catalog excludes local Microsoft mailbox pool
The system SHALL NOT include `local_ms_pool` in the built-in mailbox provider catalog returned by provider definition seeding or configuration options APIs.

#### Scenario: Listing mailbox provider definitions
- **WHEN** the application initializes built-in provider definitions and a client requests the mailbox provider catalog
- **THEN** the returned list SHALL NOT contain an entry with `provider_key` equal to `local_ms_pool`

### Requirement: Mailbox factory rejects removed local Microsoft pool provider
The system SHALL reject attempts to instantiate `local_ms_pool` or its alias `local_ms` through the mailbox provider factory.

#### Scenario: Creating a mailbox with removed provider key
- **WHEN** a caller invokes mailbox creation with `provider="local_ms_pool"` or `provider="local_ms"`
- **THEN** the factory SHALL raise an unsupported/unknown mailbox provider error instead of loading a local Microsoft pool driver

### Requirement: GitHub preflight hint references only supported Outlook pool provider
The GitHub browser registration preflight log SHALL NOT recommend the removed `local_ms_pool` provider.

#### Scenario: Running GitHub browser preflight with non-recommended mailbox provider
- **WHEN** GitHub browser registration preflight runs with a `mail_provider` other than `outlook_email_api`
- **THEN** the risk tip message SHALL recommend `outlook_email_api` without referencing `local_ms_pool`
