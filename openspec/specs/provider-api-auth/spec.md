# provider-api-auth Specification

## Purpose

Defines scoped `sk-...` API Key authentication, plaintext-retrievable admin key management with masked `key_preview`, `/v1` ingress hardening, structured error responses, `X-Request-Id` call audit logging/stats/cleanup, and capability discovery for external provider service consumption.

## Requirements

### Requirement: External /v1 routes enforce fail-closed API key, IP allowlist, and domain scope checks
Every `/v1/*` request SHALL authenticate fail-closed using an active, non-expired `sk-...` API key supplied via `X-API-Key` or case-insensitive `Authorization: Bearer`. Missing, unknown, disabled, or expired keys SHALL return HTTP `401`. Valid keys failing IP/CIDR allowlist or domain scope (`mailbox`, `sms`, `captcha`, `proxy`, `vision`, `*`) SHALL return HTTP `403`. External keys SHALL NOT grant access to `/api/*` management routes.

#### Scenario: Missing, disabled, or expired API key is rejected with structured error
- **WHEN** a client calls `/v1/*` without a key, with a disabled key, or with a key past `expires_at`
- **THEN** the server responds with HTTP `401` and `{"code": "<API_KEY_REQUIRED|INVALID_API_KEY|API_KEY_DISABLED|API_KEY_EXPIRED>", "message": "...", "request_id": "req_..."}`

#### Scenario: IP outside key allowlist is forbidden
- **WHEN** an active key configures a non-empty `ip_whitelist` (IPs or CIDRs) and a request arrives from an unlisted client IP
- **THEN** the server responds with HTTP `403` and `code: "IP_RESTRICTED"`

#### Scenario: Valid key without domain scope is forbidden
- **WHEN** an active key scoped only to `["mailbox"]` calls `POST /v1/sms/activations`
- **THEN** the server responds with HTTP `403` and `code: "SCOPE_FORBIDDEN"`

#### Scenario: Matching scope or wildcard succeeds and throttles last_used_at writes
- **WHEN** a client authenticates via `X-API-Key` or `Authorization: bearer <sk-...>` using an active key covering `captcha` or `*`
- **THEN** the server permits `/v1/captcha/*` and updates `last_used_at` (throttled to at most once every 30 seconds per key)

#### Scenario: External API key cannot access management plane
- **WHEN** `APP_PASSWORD` is configured and a client sends a valid `/v1` API key to `GET /api/provider-settings?provider_type=mailbox`
- **THEN** the management `AuthMiddleware` responds with HTTP `401`

### Requirement: External /v1 ingress rejects query keys, oversized credentials, and oversized request bodies
`/v1/*` routes SHALL reject requests carrying `?key=` or `?api_key=` query parameters with HTTP `400` (`QUERY_API_KEY_FORBIDDEN`), reject API key headers longer than `128` bytes with HTTP `401` (`INVALID_API_KEY`), and reject request bodies exceeding `10 MB` with HTTP `413` (`REQUEST_BODY_TOO_LARGE`).

#### Scenario: Query parameter API key is rejected
- **WHEN** a client calls `GET /v1/providers?api_key=sk-test` or `GET /v1/providers?key=sk-test`
- **THEN** the server responds with HTTP `400` and `code: "QUERY_API_KEY_FORBIDDEN"`

#### Scenario: Oversized API key header is rejected without database lookup
- **WHEN** a client sends an `X-API-Key` or Bearer value longer than `128` bytes
- **THEN** the server responds with HTTP `401` and `code: "INVALID_API_KEY"`

#### Scenario: Oversized request body is rejected with HTTP 413
- **WHEN** a client sends a `/v1/*` request body larger than `10 MB`
- **THEN** the server responds with HTTP `413` and `code: "REQUEST_BODY_TOO_LARGE"`

### Requirement: Administrators manage user-named sk-... keys under /api/api-keys with plaintext and key_preview
The system SHALL expose management CRUD routes under `/api/api-keys` to create, list (with `search`, `status`, and `scope` filters plus `today_calls` / `total_calls`), update (`name`, `scopes`, `ip_whitelist`, `enabled`, `expires_at`), and delete API keys. Generated keys SHALL use `sk-<random>`, store both plaintext `key` and masked `key_preview`, and accept `expires_at` or `expires_in_days` on creation.

#### Scenario: Creating and listing keys returns custom name, key_preview, and retrievable api_key
- **WHEN** an administrator sends `POST /api/api-keys` with `name`, `scopes`, optional `ip_whitelist`, and optional `expires_in_days`
- **THEN** the response returns `name`, plaintext `api_key` starting with `sk-`, masked `key_preview`, and computed `expires_at`
- **AND** `GET /api/api-keys` returns those fields along with `today_calls` and `total_calls` counts

#### Scenario: Invalid scopes, IP/CIDR entries, or expires_in_days are rejected
- **WHEN** an administrator calls `POST /api/api-keys` or `PATCH /api/api-keys/{key_id}` with unknown/empty scopes, malformed IP/CIDR strings, or `expires_in_days <= 0`
- **THEN** the server responds with HTTP `400`

#### Scenario: Updating or deleting a key takes effect immediately
- **WHEN** an administrator updates scopes/IPs, disables a key via `PATCH /api/api-keys/{key_id}`, or deletes it via `DELETE /api/api-keys/{key_id}`
- **THEN** subsequent `/v1/*` requests enforce the updated state immediately

### Requirement: Every /v1 request is audited in api_call_logs with X-Request-Id, stats, and cleanup
Every `/v1/*` response SHALL include a unique `X-Request-Id` header and persist a sanitized `api_call_logs` row (including `api_key_id` even on early-exit `401`/`403` rejections, and never storing raw `image_b64` or API key strings). Administrators SHALL query logs via `GET /api/provider-api/logs`, view summary metrics via `GET /api/provider-api/stats`, and prune old entries via `DELETE /api/provider-api/logs?before_days=...`.

#### Scenario: Early-exit 401/403 rejections attribute api_key_id in call logs
- **WHEN** a disabled, expired, IP-restricted, or scope-limited key calls a `/v1/*` endpoint
- **THEN** the response carries `X-Request-Id` and the matching `api_call_logs` row records both `api_key_id` and the rejected `status_code`

#### Scenario: Admin stats summarize call volume, success rate, latency, and active sessions
- **WHEN** an administrator calls `GET /api/provider-api/stats` (optionally filtered by `days` or `api_key_id`)
- **THEN** the response returns `total_calls`, `success_calls`, `success_rate`, `avg_latency_ms`, and `active_sessions`

#### Scenario: Deleting an API key preserves historical logs and cleanup prunes old rows
- **WHEN** an administrator deletes a key from `api_keys`
- **THEN** existing `api_call_logs` rows remain queryable with `api_key_id` set to `null`
- **AND** calling `DELETE /api/provider-api/logs?before_days=30` deletes rows older than 30 days and returns `{"ok": true, "deleted": <count>}`

### Requirement: Capability discovery lists enabled providers without leaking secrets
`GET /v1/providers` SHALL return enabled providers accessible to the authenticated key's scopes, optionally filtered by `provider_type`. Each entry SHALL expose only public metadata (`provider_type`, `provider_key`, `label`, `description`, `is_default`) and SHALL NEVER include `config` or `auth` secrets.

#### Scenario: Discovery filters by caller scopes and omits secrets
- **WHEN** a client with scopes `["mailbox", "captcha"]` calls `GET /v1/providers`
- **THEN** the response lists only enabled `mailbox` and `captcha` providers without any `config`, `auth`, API keys, or passwords

### Requirement: Unknown /v1 paths return structured JSON 404 instead of SPA HTML
When compiled frontend assets exist in `static/`, unmatched `/v1/*` requests SHALL return HTTP `404` structured JSON rather than falling back to `index.html`.

#### Scenario: Unmatched GET under /v1 returns 404 JSON
- **WHEN** a client sends `GET /v1/nonexistent` while `static/index.html` is present
- **THEN** the server returns HTTP `404` with a JSON error payload instead of `text/html`
