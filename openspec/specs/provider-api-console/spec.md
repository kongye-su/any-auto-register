# provider-api-console Specification

## Purpose

Defines the Web UI management console pages for Provider API keys (`/keys`), Provider API call logs & service sessions (`/logs`), and an interactive API-key-free Provider Workbench (`/workbench`) for running follow-up Mailbox and SMS operations via existing sessions or upstream external IDs.

## Requirements

### Requirement: Sidebar exposes dedicated non-/api routes for API Keys, API Logs, and Provider Workbench
The React application shell SHALL register `/keys` (API 密钥), `/logs` (API 日志), and `/workbench` (服务工作台) in both the sidebar navigation and router without using any `/api`-prefixed frontend route path.

#### Scenario: Navigating via sidebar opens API Keys, API Logs, and Provider Workbench
- **WHEN** an authenticated user clicks "API 密钥", "API 日志", or "服务工作台" in the sidebar
- **THEN** the browser navigates to `/keys`, `/logs`, or `/workbench` and renders the corresponding view inside the application shell

### Requirement: API Keys page provides masked key display, copy/reveal, filtering, and full CRUD
The `/keys` page SHALL display the `/v1` base URL copy bar, support search/status/scope filters, and render a key table showing `name` (with IP-whitelist indicator), masked `key_preview` with per-row reveal and full `api_key` copy, scope badges, status toggle, today/total call counts, timestamps, and actions to edit, open filtered logs (`/logs?api_key_id=<id>`), or delete.

#### Scenario: Default table view masks keys using key_preview while allowing reveal and copy
- **WHEN** the `/keys` page loads existing API keys from `GET /api/api-keys`
- **THEN** each row displays `key_preview` by default rather than exposing raw keys in the table
- **AND** clicking the reveal button toggles plaintext `api_key` visibility for that row, and clicking copy copies the full `api_key` to the clipboard

#### Scenario: Creating and editing an API key via modal updates the table
- **WHEN** the user opens the Create/Edit Key modal, enters a custom `name`, selects one or more scopes, optionally sets `expires_in_days` / `expires_at` and `ip_whitelist`, and submits
- **THEN** the page submits to `POST /api/api-keys` or `PATCH /api/api-keys/{id}` and refreshes the key list with the saved changes

### Requirement: API Logs page provides summary stats, Call Logs and Service Sessions tabs, detail inspection, and cleanup
The `/logs` page SHALL show 4 summary stat cards (`GET /api/provider-api/stats`) and two tabs: **调用日志** (`api_call_logs`) and **服务会话** (`provider_sessions`). Call Logs SHALL support filters, pagination, a detail drawer, and cleanup (`DELETE /api/provider-api/logs`). Service Sessions SHALL filter by key/domain/status, show handles, resources, and results, and link to Call Logs (`session_id`) and `/workbench?session_id=<id>`.

#### Scenario: Inspecting call log details and pruning old logs
- **WHEN** the user filters call logs on `/logs` and selects a row
- **THEN** the detail drawer displays the `request_id`, `method`, `path`, `status_code`, `error`, and formatted `request_summary` / `response_summary`
- **AND** confirming the cleanup dialog triggers `DELETE /api/provider-api/logs?before_days=...` and refreshes both stats and table rows

#### Scenario: Cross-navigating from API Keys or Service Sessions to Logs or Workbench
- **WHEN** the user clicks "查看日志" on a key row in `/keys`, clicks "关联日志" on a session row, or clicks "继续使用" on a session row
- **THEN** the app navigates to `/logs?api_key_id=<id>`, `/logs?session_id=<id>`, or `/workbench?session_id=<id>` with the target preselected

### Requirement: Provider Workbench performs follow-up Mailbox and SMS operations via non-/v1 management APIs without API keys
The backend SHALL expose resource-oriented `/api/provider-workbench/*` routes (management auth, no `/v1` key): `GET /providers`, `GET /account-resources`, `POST /mailbox/accounts` (`201`), `POST /mailbox/wait-code`, `POST /mailbox/wait-link`, `POST /sms/activations` (`201`), `POST /sms/wait-code`, `POST /sms/complete`, and `DELETE /sms/activations`. `/workbench` SHALL call them directly; legacy `/mailbox/allocate`, `/sms/rent`, and `POST /sms/cancel` SHALL NOT exist.

#### Scenario: Reuse a registered account's saved mailbox resource without copying credentials
- **WHEN** an operator searches an email address in `/workbench` via `GET /api/provider-workbench/account-resources?q=...`, selects a returned `account_resource_id`, and clicks "获取验证码"
- **THEN** the listing returns only non-secret metadata (`id`, `account_id`, `provider_type`, `provider_key`, `resource_id`, `resource_value`)
- **AND** `POST /api/provider-workbench/mailbox/wait-code` loads `credentials_json` server-side to fetch the new verification code

#### Scenario: Receive a new verification code for an existing mailbox using external ID without an API key
- **WHEN** an operator opens `/workbench`, switches to External ID mode, selects a `mailbox` `provider_key`, enters the upstream `external_id` and/or `email`, enables "仅等待新邮件" (`ignore_existing: true`), and clicks "获取验证码"
- **THEN** the page calls `POST /api/provider-workbench/mailbox/wait-code` (without any `/v1` API key)
- **AND** the backend snapshots current message IDs at request start so prior verification emails are ignored and returns the newly arrived code to the UI

#### Scenario: Resume an existing SMS activation by session ID or upstream activation_id
- **WHEN** an operator opens `/workbench?session_id=<sms_id>` or enters a `sms` `provider_key` + upstream `external_id` (`activation_id`) and triggers "获取短信验证码", "标记成功", or "取消释放"
- **THEN** the page calls `POST /api/provider-workbench/sms/wait-code`, `POST /api/provider-workbench/sms/complete`, or `DELETE /api/provider-workbench/sms/activations` without requiring an API key
- **AND** when operating on a persisted `session_id`, the backend updates `provider_sessions.status`, `result_json`, and `closed_at` accordingly

#### Scenario: Repeated follow-up code fetch on the same session ignores previously received codes
- **WHEN** an operator has already received one verification code for a mailbox session and triggers "获取验证码" again with `ignore_existing: true`
- **THEN** the backend refreshes `before_ids` from the mailbox's current message IDs before polling and waits for a newly arriving code instead of returning the old code

#### Scenario: Allocate mailbox and rent SMS return HTTP 201 via resource endpoints
- **WHEN** an operator allocates a mailbox via `POST /api/provider-workbench/mailbox/accounts` or rents a number via `POST /api/provider-workbench/sms/activations`
- **THEN** the server responds with HTTP `201` and persists the new active session
