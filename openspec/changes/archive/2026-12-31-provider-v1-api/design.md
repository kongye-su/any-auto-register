# Design

## Context

See `proposal.md` for motivation and scope.

Architectural constraints verified against the rebased post-`refine-providers` / post-`fix-auth-session` repository (MUST NOT be broken):
- `tests/test_architecture_layers.py` enforces strict import boundaries with **zero exemptions** (`BASELINE_EXEMPTIONS = set()`):
  - `main.py` → `{api, app, db}`
  - `api/` (including `api/api_keys.py`, `api/provider_v1.py`, `api/provider_workbench.py`) → `{api, app}` ONLY (zero imports of `db/`, `core/`, `platforms/`, `providers/`; zero direct external HTTP calls in routers)
  - `app/` → `{app, db, platforms, providers, core}`, and **ONLY `app/providers/`** may import `providers` root or `providers.*.base` (`BaseMailbox`, `BaseSmsProvider`, `BaseCaptcha`, `BaseProxyProvider`, `BaseVision`)—never statically import concrete driver modules (e.g., `providers.mailbox.instant_mail`, `providers.sms.herosms`)
  - `db/` → `{db, core}`
  - `providers/`, `platforms/`, and `core/` remain untouched by this change; legacy directories (`domain/`, `application/`, `infrastructure/`, `services/`) must never be reintroduced.
- `AuthMiddleware` (`api/auth.py`, now using HMAC-SHA256 derived session tokens + `HttpOnly` `_auth` cookie) guards `/api/*` only; mounting the external API at `/v1` keeps management authentication and external API Key authentication completely decoupled.
- Frontend SPA routes must never begin with `/api` (per user constraint), so new management pages mount at `/keys`, `/logs`, and `/workbench`.
- All 5 provider contracts (`providers/{mailbox,sms,captcha,proxy,vision}/base.py`) are synchronous blocking I/O interfaces (`wait_for_code`, `get_code`, `solve_turnstile`, `answer_images`).
- `main.py` registers a catch-all SPA fallback `GET /{full_path:path}` when `static/` exists; `/v1` routes must mount before it and `spa_fallback` must raise `404` for unmatched `/v1/` paths so external clients never receive `index.html`.

## Goals / Non-Goals

**Goals:**
- Provide a versioned `/v1/*` external API across all 5 provider domains without leaking internal provider credentials or driver-specific URL paths.
- Persist plaintext-retrievable API keys with masked `key_preview` (`api_keys`), stateful provider service records (`provider_sessions`), and per-request call audit logs (`api_call_logs`) in SQLite with composite indexes.
- Enforce fail-closed `sk-...` API Key auth, IP/CIDR allowlist, per-domain scopes, ingress guards (no query keys, credential length cap, 10 MB body limit), per-key session handle ownership isolation, throttled `last_used_at` updates, and structured error bodies with `X-Request-Id` traceability.
- Provide three native React management pages (`/keys`, `/logs`, and `/workbench`) covering API key management, call/session inspection, and API-key-free interactive follow-up operations via external IDs or saved sessions.
- Keep all provider imports strictly inside `app/providers/` and prevent blocking provider calls from stalling the FastAPI event loop.

**Non-Goals:**
- Modifying any driver under `providers/` or changing existing `/api/*` account/task/platform management contracts.
- Multi-tenant user accounts, USD billing/quota windows, idempotency tables, or async cleanup job tables.

## Data Model (3 Tables)

```mermaid
erDiagram
    api_keys ||--o{ api_call_logs : "records"
    api_keys ||--o{ provider_sessions : "owns"
    provider_sessions ||--o{ api_call_logs : "referenced_by"

    api_keys {
        int id PK
        string name
        string key UK
        string key_preview
        string scopes_json
        string ip_whitelist_json
        bool enabled
        datetime expires_at
        datetime last_used_at
        datetime created_at
        datetime updated_at
    }

    provider_sessions {
        string id PK
        int api_key_id FK
        string provider_type
        string provider_key
        string external_id
        string resource_value
        string status
        string context_json
        string result_json
        datetime expires_at
        datetime created_at
        datetime closed_at
    }

    api_call_logs {
        int id PK
        string request_id UK
        int api_key_id FK
        string session_id FK
        string method
        string path
        string provider_type
        string provider_key
        string action
        int status_code
        int latency_ms
        string client_ip
        string error
        string request_summary_json
        string response_summary_json
        datetime created_at
    }
```

### Table Details & Indexes

1. **`api_keys` (`ApiKeyModel`)**
   - `id`: `int` PK
   - `name`: `str` — user-defined label for the API key (editable in `/keys` UI)
   - `key`: `str`, unique, indexed — full `sk-<random>` plaintext key retained so administrators can reveal/copy keys anytime (strictly protected behind management auth on `/api/api-keys`, never written to `api_call_logs`)
   - `key_preview`: `str`, indexed — masked display string (e.g., `sk-8f2a...9c1d`) rendered by default in `/keys` table rows and searchable without exposing raw secrets
   - `scopes_json`: `str` — JSON list of scopes from `{"mailbox", "sms", "captcha", "proxy", "vision", "*"}`
   - `ip_whitelist_json`: `str` — JSON list of allowed IPs/CIDRs (default `"[]"`, empty means unrestricted)
   - `enabled`: `bool`, default `True`, indexed
   - `expires_at`: `datetime | None`, indexed — optional expiration timestamp (creatable via explicit `expires_at` or convenience `expires_in_days`)
   - `last_used_at`: `datetime | None`, indexed — updated at most once every 30s per key
   - `created_at` / `updated_at`: `datetime` (UTC)

2. **`provider_sessions` (`ProviderSessionModel`)**
   - `id`: `str` PK — opaque handle returned to callers (`mbx_<token>` or `sms_<token>`)
   - `api_key_id`: `int | None`, FK → `api_keys.id` (`ondelete="SET NULL"`), indexed — owner key for isolation
   - `provider_type`: `str`, indexed — `"mailbox"` | `"sms"`
   - `provider_key`: `str`, indexed — resolved provider key (e.g., `instant_mail_api`, `herosms`)
   - `external_id`: `str`, indexed — upstream resource ID (`MailboxAccount.account_id` or `SmsActivation.activation_id`)
   - `resource_value`: `str`, indexed — human-usable value (`email` or `phone_number`)
   - `status`: `str`, indexed — `"active"` | `"completed"` | `"cancelled"` | `"expired"` | `"failed"`
   - `context_json`: `str` — server-private recovery state (mailbox `extra` + initial `before_ids`; SMS `service`, `country`, `metadata`); never returned to external clients or default admin list responses
   - `result_json`: `str` — persisted outcome summary (received `code`/`link` or terminal error)
   - `expires_at`: `datetime`, indexed — session TTL deadline (default 30m for mailbox, 20m for SMS)
   - `created_at`: `datetime`, indexed
   - `closed_at`: `datetime | None` — set when transitioning out of `active` (no redundant `updated_at`)
   - **Composite indexes**: `ix_provider_sessions_key_status_created (api_key_id, status, created_at)`, `ix_provider_sessions_status_expires (status, expires_at)`.

3. **`api_call_logs` (`ApiCallLogModel`)**
   - `id`: `int` PK — internal monotonic primary key for efficient pagination
   - `request_id`: `str`, unique, indexed — external correlation ID (`req_<random>`) also sent in `X-Request-Id` response header and structured error bodies
   - `api_key_id`: `int | None`, FK → `api_keys.id` (`ondelete="SET NULL"`), indexed — populated as soon as a key row matches, including early-exit `401`/`403` rejections; `None` on unknown key or after key deletion
   - `session_id`: `str | None`, FK → `provider_sessions.id` (`ondelete="SET NULL"`), indexed — links stateful calls to their session record
   - `method` / `path`: `str` / `str`, indexed
   - `provider_type` / `provider_key` / `action`: `str`, indexed — normalized domain, concrete provider, and action (`discover`, `allocate`, `wait_code`, `wait_link`, `rent`, `complete`, `cancel`, `solve_turnstile`, `solve_image`, `acquire`, `answer`)
   - `status_code`: `int`, indexed — single source of truth for outcome (no redundant `status` string column)
   - `latency_ms`: `int` — end-to-end duration in milliseconds
   - `client_ip`: `str`
   - `error`: `str` — sanitized error summary
   - `request_summary_json` / `response_summary_json`: `str` — sanitized metadata summaries (omitting `image_b64` blobs, API key strings, and private `context_json`)
   - `created_at`: `datetime`, indexed
   - **Composite indexes**: `ix_api_call_logs_key_created (api_key_id, created_at)`, `ix_api_call_logs_type_created (provider_type, created_at)`.

## Decisions

### 1. Plaintext `sk-...` Key + `key_preview` + 30s `last_used_at` Throttle
- **Choice**: Generate keys as `f"sk-{secrets.token_urlsafe(32)}"` (≤ 128 bytes), store both `key` and `key_preview = f"{key[:7]}...{key[-4:]}"`, verify matched key with `hmac.compare_digest`, and return both `key_preview` and `api_key` on `/api/api-keys` (defaulting the UI table to `key_preview` with click-to-reveal and copy). Throttle `last_used_at` writes via in-memory `_last_touched: dict[int, float]` (30s minimum interval, ignoring non-fatal DB write errors).
- **Rationale**: Combines screen-safe masked display (`key_preview`) with repeatable copy UX (matching `sub2api`'s `KeysView.vue`) while preventing SQLite write-lock contention.

### 2. `/v1` Ingress Guards, IP/CIDR Allowlist & Structured Error Format
- **Choice**:
  - Before auth lookup, reject `?key=` / `?api_key=` query params (`400`, `QUERY_API_KEY_FORBIDDEN`), reject credentials > `128` bytes (`401`, `INVALID_API_KEY`), and enforce a `10 MB` request body limit on `/v1/*` (`413`, `REQUEST_BODY_TOO_LARGE`).
  - Validate `ip_whitelist` entries on write using stdlib `ipaddress.ip_network(entry, strict=False)` and enforce on every `/v1/*` call when non-empty (`403`, `IP_RESTRICTED`).
  - Standardize every `/v1/*` error response as `{"code": "<CODE>", "message": "<human text>", "request_id": "req_<hex>"}` with matching `X-Request-Id` header.

### 3. Early-Exit Audit Attribution, Stats & Simple Log Pruning
- **Choice**: Attach audit metadata (`request_id`, `started_at`, `api_key_id`, `provider_type`, `provider_key`, `action`, `session_id`, summaries) onto `request.state`. Once `api_keys` lookup finds a row, populate `api_key_id` before running `enabled`/`expires_at`/`ip_whitelist`/`scope` checks so rejected requests are attributed to the exact key. Expose `GET /api/provider-api/stats` (single aggregation query for `/logs` stat cards), `GET /api/provider-api/logs` (filtering by `api_key_id`, `provider_type`, `status_group`/`status_code`, `request_id`, `session_id`, `days`, pagination), and `DELETE /api/provider-api/logs?before_days=...`.

### 4. Persistent `provider_sessions` + Strict Explicit `provider_key` + Process-Local Hot Cache + Sync Threadpool
- **Choice**: Persist every Mailbox and SMS allocation in `provider_sessions` alongside a thread-safe hot cache (`dict[str, tuple[provider_instance, expires_at]]`). On cache miss, load the DB row, verify `api_key_id` ownership and `expires_at`, and reconstruct the provider via `provider_factory` + `context_json`.
- **Explicit `provider_key` semantics**: When `provider_key` is omitted on Mailbox allocation, delegate to `provider_factory.create_mailbox("")` (default + enabled fallback obeying `BaseMailbox.supports_fallback`). When `provider_key` is explicitly provided, instantiate **only** that single provider (e.g., via `create_saved_mailbox(provider_key)` / strict single-provider helper in `provider_factory.py`) and never silently fall back to a different provider on failure.
- **Blocking I/O**: Define `/v1/*` and `/api/provider-workbench/*` route handlers as regular `def` functions so FastAPI offloads blocking provider I/O to its worker threadpool with `timeout` capped at `180s` (`120s` for vision).

### 5. Interactive Provider Workbench (`/api/provider-workbench/*` + `/workbench`)
- **Choice**: Expose management-plane routes under `/api/provider-workbench/*` (`api/provider_workbench.py`) that reuse `app/providers/provider_service.py` directly without requiring a `/v1` API key (protected by existing `AuthMiddleware` Web UI session auth):
  - `GET /api/provider-workbench/providers`: list enabled `mailbox` and `sms` provider keys/labels (zero secrets).
  - `GET /api/provider-workbench/account-resources`: search saved `account_provider_resources` rows by `q` (email/handle) and `provider_type` (default `"mailbox"`), returning only non-secret identifiers (`id`, `account_id`, `provider_type`, `provider_key`, `resource_id`, `resource_value`) so operators can resume any previously registered account's inbox without copying `credentials_json`.
  - `POST /api/provider-workbench/mailbox/allocate`: allocate a fresh mailbox (strict single-provider when `provider_key` is given; persisted in `provider_sessions` with `api_key_id=None`).
  - `POST /api/provider-workbench/mailbox/wait-code` & `wait-link`: accept ONE of (a) `session_id` (loaded from `provider_sessions` without API-key ownership restriction for the admin), (b) `account_resource_id` (loaded server-side from `account_provider_resources` including `credentials_json` without exposing credentials to the browser), OR (c) direct external target (`provider_key`, `email`, `external_id`, optional `extra` dict) to reconstruct `MailboxAccount` and invoke `wait_for_code` / `wait_for_link`.
  - `POST /api/provider-workbench/sms/rent`: rent a new SMS number (persisted in `provider_sessions` with `api_key_id=None`).
  - `POST /api/provider-workbench/sms/{wait-code|complete|cancel}`: accept EITHER `session_id` OR direct external target (`provider_key`, `external_id` as `activation_id`).
- **Repeated Code Reception (`ignore_existing`)**:
  - When `ignore_existing=True` (default in `/workbench`), `wait_for_code` / `wait_for_link` snapshots `mailbox.get_current_ids(account)` at the start of the wait call (unioning with any stored initial `before_ids`), guaranteeing that clicking "获取验证码" a second time on the same mailbox waits for a **new** email rather than re-returning the first verification code.
  - When `ignore_existing=False`, the operator can immediately read an email that already arrived before they clicked the button.
- **Rationale**: Zero duplicated provider logic between `/v1/*` and `/api/provider-workbench/*`; operators get one-click GUI access to resume any session or raw upstream ID without creating API keys.

### 6. Frontend Console Architecture (`/keys`, `/logs`, `/workbench`)
- **Choice**: Add three standalone pages matching the existing React + Tailwind CSS variable theme (`--bg-card`, `--bg-surface`, `--border`, `--accent`) and Lucide icon set, registered in `frontend/src/App.tsx` under `NAV_ITEMS`:
  - **`/keys` (`frontend/src/pages/ApiKeys.tsx`)**: Modeled on `sub2api`'s `KeysView.vue`—top filter bar (search, status, scope) + `/v1` base URL copy chip + Create button; table with Name (+ IP shield badge), masked `key_preview` + reveal eye + copy button, Scope chips, Status toggle, Today/Total calls, Last used / Expires at, and Edit / View Logs (`/logs?api_key_id=<id>`) / Delete actions; Create/Edit modal supporting `name`, multi-select `scopes`, quick `expires_in_days` presets or custom date, and `ip_whitelist` textarea.
  - **`/logs` (`frontend/src/pages/ApiLogs.tsx`)**: Modeled on `sub2api`'s `UsageView.vue`—top 4 stat cards (`总调用` / `成功率` / `平均耗时` / `活跃会话`), two tabs (**调用日志** & **服务会话**), filter bars + Refresh / Reset / Prune Old Logs dialog, paginated tables, clickable row detail drawer displaying formatted JSON summaries and error messages, and cross-links from Service Sessions into both Call Logs (`session_id`) and `/workbench?session_id=<id>`.
  - **`/workbench` (`frontend/src/pages/ProviderWorkbench.tsx`)**: Dual-tab (**邮箱服务** / **接码服务**) interactive console. Target selector supports (a) picking an existing `provider_sessions` record (auto-selected via `?session_id=...`), (b) entering upstream `provider_key` + `external_id` (+ `email` & optional collapsible `extra` JSON for Mailbox), or (c) allocating/renting a fresh resource on the spot. Action panel runs `wait-code` (with `keyword`, `timeout`, `code_pattern`, and `ignore_existing` toggle), `wait-link`, `complete`, or `cancel`, displaying copyable results and a local history list of received codes/links during the workbench session.
- **Rationale**: Reuses existing `apiFetch` (`credentials: 'same-origin'`), `cn`, and page layout classes without introducing any new frontend dependencies. Also add `'/v1': 'http://localhost:8000'` in `frontend/vite.config.ts` `server.proxy` so the `/v1` endpoint URL copied from `/keys` works identically in both Vite dev (`5173`) and production (`8000`).

## Risks / Trade-offs

- **[Risk] Storing `api_keys.key` in plaintext exposes external keys if the SQLite database file is leaked** → Mitigation: Explicit user trade-off for repeatable reveal/copy UX; `*.db` is gitignored, `/api/api-keys` is gated by management auth, UI defaults to masked `key_preview`, and `api_call_logs` never stores key values.
- **[Risk] Pure in-memory mailbox drivers cannot recover internal state after a process restart even with `provider_sessions`** → Mitigation: Hot cache handles normal operation; self-contained drivers recover from `context_json`, while non-recoverable drivers fail cleanly with `404`/`502`.
- **[Risk] SQLite log growth under heavy external usage** → Mitigation: Redact large `image_b64` payloads and provide the `DELETE /api/provider-api/logs?before_days=...` cleanup flow directly in `/logs`.
