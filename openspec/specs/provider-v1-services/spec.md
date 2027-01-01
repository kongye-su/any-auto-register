# provider-v1-services Specification

## Purpose

Defines the versioned `/v1/*` external provider consumption endpoints across Mailbox, SMS, Captcha, Proxy, and Vision domains, backed by persistent `provider_sessions` records, per-key handle ownership isolation, timeout caps, and uniform structured error semantics.

## Requirements

### Requirement: Stateful Mailbox and SMS allocations are persisted in provider_sessions with per-key ownership
Every Mailbox (`mbx_...`) and SMS (`sms_...`) allocation SHALL persist a `provider_sessions` row recording `api_key_id`, `provider_type`, `provider_key`, `external_id`, `resource_value`, `status`, private `context_json`, `result_json`, `expires_at`, `created_at`, and `closed_at`. Handle operations SHALL verify ownership against the calling API key and reject non-owners with HTTP `404` (`HANDLE_NOT_FOUND`). Administrators SHALL inspect sessions via `GET /api/provider-api/sessions`.

#### Scenario: Cross-key access to another key's session handle is denied
- **WHEN** Key A allocates a mailbox or SMS activation and Key B calls `wait-code`, `wait-link`, `complete`, or `cancel` with that handle
- **THEN** the server responds with HTTP `404` and `code: "HANDLE_NOT_FOUND"` without exposing session existence or data

#### Scenario: Persisted session survives process hot-cache miss
- **WHEN** a valid non-expired `provider_sessions` row exists in SQLite after a hot-cache clear or restart
- **THEN** `wait-code`, `complete`, or `cancel` reconstructs the provider context from `provider_key`, `external_id`, and `context_json` and completes the operation

#### Scenario: Administrators inspect provider sessions without private context secrets
- **WHEN** an administrator calls `GET /api/provider-api/sessions` filtered by `provider_type`, `status`, or `api_key_id`
- **THEN** the response returns paginated session metadata and `result_json` while omitting raw private `context_json` secrets by default

### Requirement: Mailbox domain exposes stateful account allocation and verification waiting
Under scope `mailbox`, `POST /v1/mailbox/accounts` SHALL allocate an inbox (default + fallback when `provider_key` is omitted, or strictly that provider when specified), persist a `provider_sessions` row, and return HTTP `201` with typed `mailbox_id`, `email`, `provider_key`, and `expires_at`. `POST /v1/mailbox/accounts/{mailbox_id}/wait-code` and `wait-link` SHALL wait using that handle and record results in `result_json`.

#### Scenario: Explicit provider_key does not silently fall back to another mailbox provider
- **WHEN** a client calls `POST /v1/mailbox/accounts` with an explicit `provider_key` whose upstream allocation fails
- **THEN** the server responds with HTTP `502` (`PROVIDER_UPSTREAM_ERROR`) or `503` (`PROVIDER_UNAVAILABLE`) instead of silently switching to another enabled mailbox provider

#### Scenario: Allocate mailbox and wait for verification code
- **WHEN** an authorized client calls `POST /v1/mailbox/accounts` and then `POST /v1/mailbox/accounts/{mailbox_id}/wait-code` with `keyword` and `timeout`
- **THEN** allocation returns HTTP `201` with `mailbox_id`, `email`, `provider_key`, and `expires_at`
- **AND** `wait-code` returns HTTP `200` with `{"code": "<digits>"}` and records the code in `provider_sessions.result_json`

#### Scenario: Wait for link on unsupported mailbox driver returns HTTP 501
- **WHEN** a client calls `POST /v1/mailbox/accounts/{mailbox_id}/wait-link` against a mailbox provider that raises `NotImplementedError`
- **THEN** the server responds with HTTP `501` and `code: "PROVIDER_UNSUPPORTED"`

#### Scenario: Expired or unknown mailbox handle returns HTTP 404
- **WHEN** a client calls `wait-code` or `wait-link` with an unknown or TTL-expired `mailbox_id`
- **THEN** the server responds with HTTP `404` and `code: "HANDLE_NOT_FOUND"`

### Requirement: SMS domain exposes stateful activation rental, code waiting, completion, and cancellation
Under scope `sms`, `POST /v1/sms/activations` SHALL rent a number, persist a `provider_sessions` row, and return HTTP `201` with typed `id`, `phone_number`, `country`, `provider_key`, and `expires_at`. Clients SHALL manage that activation via `POST /v1/sms/activations/{id}/wait-code`, `POST /v1/sms/activations/{id}/complete`, and `DELETE /v1/sms/activations/{id}` (updating `status`, `result_json`, and `closed_at`). Legacy `POST .../cancel` SHALL NOT exist.

#### Scenario: Rent number, receive code, and mark complete
- **WHEN** an authorized client rents a number via `POST /v1/sms/activations`, calls `wait-code`, and then calls `complete`
- **THEN** rental returns HTTP `201` with phone details, `wait-code` returns HTTP `200` with the received SMS `code`, and `complete` returns HTTP `200` with `{"ok": true}`
- **AND** the `provider_sessions` row transitions to `status="completed"` with non-null `closed_at`

#### Scenario: Cancel activation releases rented number and closes session
- **WHEN** an authorized client calls `DELETE /v1/sms/activations/{id}`
- **THEN** the server invokes provider cancellation, transitions the session to `status="cancelled"` with `closed_at`, and returns HTTP `200` with `{"ok": true}`

### Requirement: Captcha domain exposes stateless Turnstile and image solving
Under scope `captcha`, the system SHALL expose `POST /v1/captcha/turnstile` (`page_url`, `site_key`, optional `provider_key`) and `POST /v1/captcha/image` (`image_b64`, optional `provider_key`), invoking the resolved `BaseCaptcha` provider (`ensure_ready` followed by `solve_turnstile` or `solve_image`) and returning the solved value alongside `provider_key`.

#### Scenario: Solve Turnstile challenge using default or explicit provider
- **WHEN** an authorized client calls `POST /v1/captcha/turnstile` with `page_url` and `site_key`
- **THEN** the server returns HTTP `200` with `{"token": "...", "provider_key": "..."}`

#### Scenario: Solve image captcha
- **WHEN** an authorized client calls `POST /v1/captcha/image` with a base64-encoded `image_b64`
- **THEN** the server returns HTTP `200` with `{"text": "...", "provider_key": "..."}`

### Requirement: Proxy domain exposes stateless proxy acquisition
Under scope `proxy`, the system SHALL expose `POST /v1/proxies/leases` (optional `provider_key` and `allow_static_fallback`, default `true`), returning HTTP `200` with typed `{"proxy_url": "...", "source": "..."}` from the chosen dynamic proxy provider or configured proxy pool, or HTTP `503` (`PROVIDER_UNAVAILABLE`) if no proxy is available. Legacy `POST /v1/proxy/acquire` SHALL NOT exist.

#### Scenario: Acquire proxy from pool or explicit provider
- **WHEN** an authorized client calls `POST /v1/proxies/leases` and an enabled dynamic provider or active static proxy exists
- **THEN** the server returns HTTP `200` with `proxy_url` and `source`

#### Scenario: No proxy available returns HTTP 503
- **WHEN** an authorized client calls `POST /v1/proxies/leases` while no dynamic or static proxy is available
- **THEN** the server responds with HTTP `503` and `code: "PROVIDER_UNAVAILABLE"`

### Requirement: Vision domain exposes stateless multi-image question answering
Under scope `vision`, the system SHALL expose `POST /v1/vision/answers` (`prompt`, `images`, optional `timeout`, optional `provider_key`), invoking `answer_images` on the resolved `BaseVision` provider and returning HTTP `200` with typed `{"answer": <int|null>, "raw": "...", "error": "...", "provider_key": "..."}`. Legacy `POST /v1/vision/answer` SHALL NOT exist.

#### Scenario: Answer multi-image prompt
- **WHEN** an authorized client calls `POST /v1/vision/answers` with `prompt` and non-empty base64 `images`
- **THEN** the server returns HTTP `200` with `answer`, `raw`, `error`, and `provider_key`

### Requirement: Blocking operations enforce timeout caps and structured error responses
All `/v1/*` waiting and solving endpoints SHALL cap `timeout` at `180` seconds and run blocking provider calls off the ASGI event loop. Error responses SHALL return `{"code": "...", "message": "...", "request_id": "req_..."}` mapped cleanly across `400` (`BAD_REQUEST`), `404` (`HANDLE_NOT_FOUND`), `501` (`PROVIDER_UNSUPPORTED`), `502` (`PROVIDER_UPSTREAM_ERROR`), `503` (`PROVIDER_UNAVAILABLE`), and `504` (`PROVIDER_TIMEOUT`).

#### Scenario: Waiting for code that times out returns HTTP 504 with structured error
- **WHEN** `wait-code` or `wait-link` expires without receiving a verification code or link
- **THEN** the server responds with HTTP `504` and `{"code": "PROVIDER_TIMEOUT", "message": "...", "request_id": "req_..."}`

#### Scenario: No enabled provider configured for domain returns HTTP 503
- **WHEN** a client calls a `/v1/*` endpoint without `provider_key` and no enabled provider exists for that domain
- **THEN** the server responds with HTTP `503` and `code: "PROVIDER_UNAVAILABLE"`
