# Spec Delta

## MODIFIED Requirements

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
