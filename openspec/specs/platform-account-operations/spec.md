# platform-account-operations Specification

## Purpose

Defines the stateless account-operation contract for platform plugins and the generic persistence orchestration in `app/platforms/`, and pins every externally visible behavior of account checks, platform actions, and lifecycle hooks to the pre-refactor behavior.

## Requirements

### Requirement: Behavior parity with the pre-refactor account operations
The refactor SHALL NOT change any externally visible behavior of account checks, platform actions, or lifecycle hooks: action identifiers and their accepted aliases, labels, parameter schemas, synchronous flags, response payload shapes, persisted credential targets, subscription plan updates, account overview content, error messages, and HTTP API contracts SHALL remain identical to the pre-refactor implementation.

#### Scenario: Existing action callers keep working unchanged
- **WHEN** an existing caller invokes an action by its current identifier or any alias it currently accepts (for example `payment_link_browser` from the Windsurf registration follow-up, or `create_api_key` from the frontend)
- **THEN** the action resolves to the same handler and returns the same payload as before the refactor

#### Scenario: Action listing is unchanged
- **WHEN** a client lists a platform's actions before and after the refactor
- **THEN** the returned identifiers, labels, parameter definitions, ordering, and `sync` flags are identical

### Requirement: Stateless platform instances with a platform environment
Platform plugins SHALL be stateless: account checks, action execution, and lifecycle hooks SHALL receive a `PlatformEnv` providing proxy pool access, logging, configuration access, and captcha or Turnstile solving, and plugin instances SHALL NOT retain per-call state such as the last check overview.

#### Scenario: Check overview is returned rather than stored on the instance
- **WHEN** an account check completes with overview data
- **THEN** the overview is returned as part of the `CheckResult` and no plugin instance attribute is written

#### Scenario: Concurrent checks do not share state
- **WHEN** two account checks for the same platform run concurrently on separate plugin instances
- **THEN** each check returns its own validity and overview without interference

### Requirement: Structured action results drive persistence
The orchestration layer SHALL persist credentials, OAuth tokens, subscription plans, and account overviews exclusively from the structured fields of an `ActionResult`, without inspecting the response `data` keys.

#### Scenario: Credentials declared by the platform are written to the credential table
- **WHEN** an action returns `credentials` entries
- **THEN** the orchestration layer merges them into the account credential record and marks the account as holding credentials

#### Scenario: OAuth tokens declared by the platform are written to the OAuth credential table
- **WHEN** an action returns `oauth_tokens` entries
- **THEN** the orchestration layer updates the OAuth credential record's access token, refresh token, and extra fields, and marks the account as holding credentials

#### Scenario: Plan and overview declared by the platform are persisted
- **WHEN** an action returns a non-empty `plan` or an `overview`
- **THEN** the orchestration layer updates the subscription plan or the account overview accordingly

#### Scenario: Undeclared response data is not persisted
- **WHEN** an action returns `data` containing keys that match persisted credential names but does not declare them in `credentials` or `oauth_tokens`
- **THEN** the orchestration layer returns the data to the caller without writing any credential record

### Requirement: Single source of truth for action declaration and dispatch
Each platform SHALL define its actions once with identifier, label, parameter schema, synchronous flag, accepted aliases, and handler; the action listing and the execution dispatch SHALL both read from this single definition.

#### Scenario: Listed actions are executable and executable actions are listed
- **WHEN** a platform declares an action
- **THEN** the action appears in the listing endpoint and its handler is reachable by its identifier and every declared alias

#### Scenario: Unlisted identifier is rejected
- **WHEN** an action identifier that is neither declared nor an accepted alias is invoked
- **THEN** the orchestration layer returns the same not-supported error as before the refactor

### Requirement: Platform-neutral orchestration
The orchestration layer SHALL NOT contain platform-specific branches; platform-specific response shaping, including account overview assembly, SHALL live in the platform plugin that produces the data.

#### Scenario: Platform-specific overview assembly lives in the platform
- **WHEN** an action for a platform with platform-specific usage data completes
- **THEN** the overview is assembled by that platform's plugin and the orchestration layer only persists the returned overview

### Requirement: Lifecycle hooks use the platform environment
Platform lifecycle hooks including post-registration follow-up, CPA export, OAuth worker creation, token refresh, and CPA refresh sync SHALL receive their runtime dependencies through `PlatformEnv` or explicit arguments and SHALL return the same results as before the refactor.

#### Scenario: Token refresh outcome is unchanged
- **WHEN** the lifecycle service refreshes tokens for an account
- **THEN** the returned `RefreshedTokens` or `None`, and the CPA sync outcome tuple, match the pre-refactor results
