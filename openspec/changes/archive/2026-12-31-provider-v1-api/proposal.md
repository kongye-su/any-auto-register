# Proposal

## Why

The project already encapsulates five pluggable provider domains (`mailbox`, `sms`, `captcha`, `proxy`, `vision`) behind clean base contracts and `app/providers/`, but its existing `/api/*` routes only serve configuration workflows. Exposing a dedicated, versioned `/v1/*` service API backed by persistent API key, call audit, and stateful service-session tables—paired with Web UI console pages for API keys (`/keys`), API logs/sessions (`/logs`), and an interactive Provider Workbench (`/workbench`)—lets external scripts consume providers via API keys while letting operators visually inspect usage or resume follow-up operations (such as receiving new verification codes/links) for any existing session or upstream external ID without touching API keys.

## What Changes

- Mount a dedicated external service router at `/v1` in `main.py`, isolated from the `/api/*` management plane and guarded from SPA HTML fallback on unknown `/v1/*` paths.
- Introduce **3 SQLite tables** aligned with `db/database.py` SQLModel conventions (with composite indexes):
  - `api_keys`: User-named `sk-...` API keys retaining both full plaintext `key` (for repeatable admin copy/reveal) and masked `key_preview` (for default table display), per-domain scopes (`mailbox`, `sms`, `captcha`, `proxy`, `vision`, `*`), optional `ip_whitelist_json` (IP/CIDR), `enabled`, optional `expires_at`, and 30-second-throttled `last_used_at`.
  - `provider_sessions`: Persistent records for stateful `mailbox` and `sms` allocations (`external_id`, `resource_value`, lifecycle `status`, private `context_json` for restart recovery, `result_json`, `expires_at`, `closed_at`, and `api_key_id` ownership isolation).
  - `api_call_logs`: Per-request audit trail for `/v1/*` calls (`request_id` exposed via `X-Request-Id`, `api_key_id` including early-exit `401`/`403` attribution, optional `session_id`, `provider_type`, `provider_key`, `action`, `status_code`, `latency_ms`, `client_ip`, sanitized `error` / request & response summaries).
- Harden `/v1/*` ingress and error contracts:
  - Reject `?key=` / `?api_key=` query parameters (`400`), cap API key credential length at `128` bytes (`401`), and cap `/v1/*` request body size at `10 MB` (`413`).
  - Return uniform structured errors `{"code": "...", "message": "...", "request_id": "req_..."}` across all `/v1/*` failures (`400`, `401`, `403`, `404`, `413`, `501`, `502`, `503`, `504`).
- Expose admin management, inspection, and interactive workbench routes under `/api/*` (authenticated via existing management session auth, no API key required):
  - `/api/api-keys` (CRUD with `expires_in_days` / `expires_at`, search/status/scope filtering, retrievable `api_key` + `key_preview`, and per-key `total_calls` / `today_calls` counts).
  - `/api/provider-api/stats`, `/api/provider-api/sessions`, `/api/provider-api/logs` (query + `DELETE` cleanup).
  - `/api/provider-workbench/*` (list enabled mailbox/sms providers, search saved `account_provider_resources`, allocate/rent, and perform follow-up `wait-code` / `wait-link` / `complete` / `cancel` using an existing `session_id`, a saved `account_resource_id`, or a direct upstream `provider_key` + `external_id` / `email`, sharing `app/providers/provider_service.py`).
- Expose `GET /v1/providers` discovery and domain-oriented `/v1/*` consumption endpoints across all 5 domains (`mailbox`, `sms`, `captcha`, `proxy`, `vision`) with synchronous thread-pool execution (`def` handlers), `180s` timeout caps, and strict single-provider execution (no silent fallback) whenever `provider_key` is explicitly specified.
- Add **three Web UI pages** (routed at `/keys`, `/logs`, and `/workbench`—never starting with `/api`—and linked from the sidebar):
  - **API 密钥页 (`/keys`)**: Search/status/scope filters, `/v1` endpoint copy bar, key table showing masked `key_preview` with reveal/copy toggles, scope tags, IP shield indicator, today/total call counts, quick enable/disable, create/edit modal, jump-to-logs link, and delete confirmation.
  - **API 日志页 (`/logs`)**: Top summary stat cards, two tabs (**调用日志** `api_call_logs` and **服务会话** `provider_sessions`), multi-dimensional filters, pagination, detail drawer, old-log cleanup dialog, and direct cross-links from sessions into both logs and `/workbench?session_id=...`.
  - **服务工作台 (`/workbench`)**: GUI for Mailbox and SMS follow-up operations without API keys—pick an existing session, search an existing registered account's saved mailbox resource (`account_provider_resources`), input an upstream `provider_key` + `external_id` (plus `email` / optional context), or allocate a new mailbox/phone, then repeatedly fetch new verification codes/links (with fresh-mail `ignore_existing` toggle) or complete/cancel SMS activations.
- **Explicitly Out of Scope & Architectural Invariants**:
  - Modifying existing `/api/*` account/task/platform routes or `APP_PASSWORD` Web UI session auth.
  - Per-key rate limiting or USD billing/quota enforcement.
  - Modifying `providers/`, `platforms/`, or `core/`, or relaxing any import boundary enforced by `tests/test_architecture_layers.py`.

## Capabilities

### New Capabilities
- `provider-api-auth`: Scoped `sk-...` API Key authentication (with IP/CIDR allowlist, ingress limits, and throttled `last_used_at`), plaintext-retrievable admin key management (`/api/api-keys` with `key_preview`), `/v1` gateway isolation, structured error bodies, `X-Request-Id` call audit logging (`api_call_logs` + `/api/provider-api/logs` query & cleanup + `/api/provider-api/stats`), and capability discovery (`GET /v1/providers`).
- `provider-v1-services`: Versioned `/v1/*` external provider consumption endpoints with persistent `provider_sessions` lifecycle records (and `/api/provider-api/sessions` inspection), per-key handle ownership isolation, timeout caps, and uniform structured error semantics.
- `provider-api-console`: Web UI management console providing `/keys` (API Keys), `/logs` (API Call Logs & Service Sessions), and `/workbench` (API-key-free interactive follow-up service workbench backed by `/api/provider-workbench/*`).

### Modified Capabilities
<!-- None: no existing specs under openspec/specs/. -->

## Impact

- **Database**: `db/database.py` (add `ApiKeyModel`, `ProviderSessionModel`, `ApiCallLogModel` with composite indexes), `db/api_keys_repository.py`, `db/provider_sessions_repository.py`, `db/api_call_logs_repository.py`.
- **Application Layer**: `app/providers/api_keys.py`, `app/providers/provider_api_logs.py`, `app/providers/provider_service.py` (shared by both `/v1/*` and `/api/provider-workbench/*`).
- **Backend API & Entry**: `api/api_keys.py`, `api/provider_workbench.py`, `api/provider_v1.py`, `main.py`.
- **Frontend**: `frontend/vite.config.ts` (add `/v1` dev proxy to `http://localhost:8000`), `frontend/src/App.tsx` (sidebar navigation + `/keys`, `/logs`, `/workbench` routes), `frontend/src/pages/ApiKeys.tsx`, `frontend/src/pages/ApiLogs.tsx`, `frontend/src/pages/ProviderWorkbench.tsx`, plus frontend helper tests in `frontend/test/`.
- **Tests**: `tests/test_api_keys.py`, `tests/test_provider_v1_api.py`, `tests/test_provider_workbench_api.py`, `tests/test_architecture_layers.py`, and frontend `npm test` / `lint` / `build`.
- **Dependencies**: None (Python stdlib + existing React/Tailwind/Lucide stack).
