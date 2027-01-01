# Provider API Console Spec Delta

## REMOVED Requirements

### Requirement: Provider Workbench performs follow-up Mailbox and SMS operations via non-/v1 management APIs without API keys
**Reason**: Workbench mailbox operations are replaced by explicit direct-session binding, message list browsing, and on-demand detail viewing; legacy Workbench wait endpoints (`/mailbox/wait-code`, `/mailbox/wait-link`) are removed without backward-compatibility shims.
**Migration**: Use `POST /api/provider-workbench/mailbox/sessions`, `POST /api/provider-workbench/mailbox/messages`, and `POST /api/provider-workbench/mailbox/messages/detail` in `/workbench`, while keeping Platform flows and `/v1/mailbox/accounts/{mailbox_id}/wait-code` or `wait-link` for verification waiting.

## ADDED Requirements

### Requirement: Provider Workbench performs Mailbox browsing and SMS operations via non-/v1 management APIs without API keys
The backend SHALL expose `/api/provider-workbench/*` management routes (no `/v1` API key): `GET /providers` (with `driver_type`, `direct_fields`, optional `external_id_label`), `GET /account-resources`, `POST /mailbox/accounts` (`201`), `POST /mailbox/sessions` (`201`), `POST /mailbox/messages`, `POST /mailbox/messages/detail`, `POST /sms/activations` (`201`), `POST /sms/wait-code`, `POST /sms/complete`, and `DELETE /sms/activations`. Removed legacy routes SHALL NOT exist.

#### Scenario: Reuse a registered account's saved mailbox resource to browse messages
- **WHEN** an operator searches an email address in `/workbench` via `GET /api/provider-workbench/account-resources?q=...`, selects a returned `account_resource_id`, clicks "获取邮件", and then selects a message
- **THEN** the listing returns only non-secret metadata (`id`, `account_id`, `provider_type`, `provider_key`, `resource_id`, `resource_value`)
- **AND** `POST /api/provider-workbench/mailbox/messages` and `POST /api/provider-workbench/mailbox/messages/detail` load `credentials_json` server-side to return structured message summaries and the selected message body without using any `/v1` API key

#### Scenario: Bind and browse an existing mailbox using direct provider fields without manual extra JSON
- **WHEN** an operator opens `/workbench`, switches to External ID / Direct mode, selects a `mailbox` `provider_key`, fills the provider's declared `direct_fields`, clicks bind, and then clicks "获取邮件"
- **THEN** `POST /api/provider-workbench/mailbox/sessions` validates the declared direct fields (preserving Instant Mail's deferred validation behavior), persists backend-acquired session authentication into `provider_sessions.context_json` when needed, and returns a reusable `session_id` without fetching messages
- **AND** clicking "获取邮件" calls `POST /api/provider-workbench/mailbox/messages` using that session without requiring manual `extra` JSON or a Session Token input

#### Scenario: Resume an existing SMS activation by session ID or upstream activation_id
- **WHEN** an operator opens `/workbench?session_id=<sms_id>` or enters a `sms` `provider_key` + upstream `external_id` (`activation_id`) and triggers "获取短信验证码", "标记成功", or "取消释放"
- **THEN** the page calls `POST /api/provider-workbench/sms/wait-code`, `POST /api/provider-workbench/sms/complete`, or `DELETE /api/provider-workbench/sms/activations` without requiring an API key
- **AND** when operating on a persisted `session_id`, the backend updates `provider_sessions.status`, `result_json`, and `closed_at` accordingly

#### Scenario: Allocate mailbox and rent SMS return HTTP 201 via resource endpoints
- **WHEN** an operator allocates a mailbox via `POST /api/provider-workbench/mailbox/accounts` or rents a number via `POST /api/provider-workbench/sms/activations`
- **THEN** the server responds with HTTP `201` and persists the new active session
