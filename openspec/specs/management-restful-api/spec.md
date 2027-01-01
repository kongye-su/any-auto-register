# management-restful-api Specification

## Purpose

Defines the RESTful resource naming, HTTP method semantics, status codes, error handling, and typed response contracts across all non-`/v1` management HTTP endpoints under `/api/*`.

## Requirements

### Requirement: Accounts management exposes RESTful CRUD and consolidated export, import, delete, and check resources
`/api/accounts` SHALL expose CRUD (`GET`, `POST` `201`, `GET|PATCH|DELETE /{account_id}`, batch `DELETE /api/accounts`), `GET /stats`, `POST /checks` (`202`), `GET|POST /exports`, and `POST /imports`. Legacy `/export/*`, `/import/*`, `POST /delete`, and `POST /check` routes SHALL NOT exist.

#### Scenario: Consolidated account export replaces per-platform export routes
- **WHEN** an authenticated client sends `POST /api/accounts/exports` with `platform`, `format` (such as `json`, `csv`, `sub2api`, `cpa`, `kiro-go`, `any2api`, `grok-sso`, `grok-cpa`, or platform archive), and selection criteria
- **THEN** the server responds with HTTP `200` and streams the matching export artifact with `Content-Disposition`
- **AND** requesting an unknown `format` returns HTTP `400`

#### Scenario: Consolidated account import replaces per-platform import routes
- **WHEN** an authenticated client sends `POST /api/accounts/imports` with `platform` and either `lines` or raw `text`
- **THEN** the server imports the accounts using the platform parser or generic line parser and returns a typed import summary

#### Scenario: Batch and single account deletion use HTTP DELETE
- **WHEN** an authenticated client sends `DELETE /api/accounts/{account_id}` or `DELETE /api/accounts` with `platform` and `ids`
- **THEN** the server deletes the matching account(s) and returns the typed deletion result
- **AND** `DELETE /api/accounts/{account_id}` returns HTTP `404` when the account does not exist

### Requirement: Platform metadata, actions, capabilities, and OAuth tasks follow nested resource paths
The management API SHALL expose platform listings at `GET /api/platforms`, actions at `GET /api/platforms/{platform}/actions`, capabilities at `GET /api/platforms/{platform}/capabilities`, account action execution at `POST /api/accounts/{account_id}/actions/{action_id}` (`202`), and Grok OAuth tasks at `POST /api/platforms/grok/oauth-tasks` (`202`). Legacy `/api/actions/*` and `POST /api/oauth/grok` paths SHALL NOT exist.

#### Scenario: Querying platform actions and executing an account action
- **WHEN** an authenticated client calls `GET /api/platforms/{platform}/actions` and then `POST /api/accounts/{account_id}/actions/{action_id}`
- **THEN** the actions endpoint returns the typed action catalog for that platform
- **AND** executing an action enqueues a background task and returns HTTP `202` with the task snapshot

### Requirement: Tasks and task logs are separated into non-conflicting RESTful collections
The management API SHALL expose tasks under `/api/tasks` (`GET`, `POST` returning `201`, `GET /{task_id}`, `DELETE /{task_id}`, `DELETE /api/tasks`, `POST /{task_id}/cancellations`, `GET /{task_id}/events`, `GET /{task_id}/events/stream`) and expose historical registration logs separately at `GET /api/task-logs`. Legacy `/api/tasks/register`, `POST /api/tasks/delete`, `/api/tasks/{task_id}/cancel`, `/api/tasks/logs`, and `/api/tasks/{task_id}/logs/stream` SHALL NOT exist.

#### Scenario: Task logs endpoint is independent of task detail routing
- **WHEN** an authenticated client calls `GET /api/task-logs`
- **THEN** the server returns HTTP `200` with paginated registration task log records rather than matching `/api/tasks/{task_id}`

#### Scenario: Creating, cancelling, and deleting tasks use standard HTTP methods
- **WHEN** an authenticated client creates a registration task via `POST /api/tasks`, cancels it via `POST /api/tasks/{task_id}/cancellations`, and deletes tasks via `DELETE /api/tasks` or `DELETE /api/tasks/{task_id}`
- **THEN** task creation returns HTTP `201`, cancellation updates the task state, and deletion removes the matching tasks

### Requirement: Proxies management uses idempotent updates and query-filtered bulk deletion
The management API SHALL expose proxy resources under `/api/proxies` (`GET`, `POST` returning `201`, `POST /batch` returning `201`, idempotent `PATCH /{proxy_id}` accepting `is_active`, `DELETE /{proxy_id}`, `DELETE /api/proxies` with optional `status=invalid`, and `POST /checks` returning `202`). Legacy `/api/proxies/bulk`, `DELETE /api/proxies/invalid`, `PATCH /api/proxies/{proxy_id}/toggle`, and `POST /api/proxies/check` SHALL NOT exist.

#### Scenario: Updating proxy active state is idempotent via PATCH
- **WHEN** an authenticated client sends `PATCH /api/proxies/{proxy_id}` with `{"is_active": false}` twice in succession
- **THEN** both requests return HTTP `200` with `is_active: false`

#### Scenario: Deleting invalid proxies uses query filter on collection
- **WHEN** an authenticated client sends `DELETE /api/proxies?status=invalid`
- **THEN** the server deletes only inactive/invalid proxies and returns the deleted count

### Requirement: Provider definitions, settings, tests, and auxiliary queries follow resource-scoped REST paths
`/api/provider-definitions` SHALL expose `GET`, `GET /drivers`, `POST` (`201`), `PUT|DELETE /{definition_id}`; `/api/provider-settings` SHALL expose `GET`, `POST` (`201`), `PUT|DELETE /{definition_id}`, `POST /tests`; driver helpers SHALL live under `/api/providers/{provider_type}/{provider_key}/*`. Legacy ID-less `PUT`, `/test`, `/instant-mail-domains`, and `/api/sms/*` SHALL NOT exist.

#### Scenario: Updating a provider setting requires definition_id in path
- **WHEN** an authenticated client sends `PUT /api/provider-settings/{definition_id}` with updated configuration
- **THEN** the server updates that definition's settings and returns HTTP `200` with the saved setting

#### Scenario: Instant Mail domain discovery lives under provider-scoped namespace
- **WHEN** an authenticated client calls `GET /api/providers/mailbox/instant-mail/domains`
- **THEN** the server returns the available Instant Mail domain options without nesting driver-specific routes under `/api/provider-settings`

### Requirement: System, lifecycle, configuration, statistics, and health endpoints use consistent namespaces and typed responses
System routes SHALL live under `/api/system` (`GET /version`, `GET|PATCH /solver`, `POST /solver/restarts`); lifecycle SHALL use `POST /api/lifecycle/{validity-checks|token-refreshes|trial-warnings}`; `POST /api/api-keys` SHALL return `201`. All `/api/*` JSON endpoints SHALL declare typed OpenAPI response schemas without route shadowing. Legacy `/api/version`, `/api/solver/*`, and `/api/lifecycle/{check,refresh,warn}` SHALL NOT exist.

#### Scenario: System version and solver management are grouped under /api/system
- **WHEN** an authenticated client calls `GET /api/system/version`, `GET /api/system/solver`, `PATCH /api/system/solver`, or `POST /api/system/solver/restarts`
- **THEN** each endpoint responds with its typed JSON payload under the `/api/system` namespace

#### Scenario: No route shadowing occurs across registered management routes
- **WHEN** the FastAPI application mounts all `/api/*` routers
- **THEN** no parameterized path segment shadows a more specific static path segment for the same HTTP method
