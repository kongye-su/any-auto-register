# Proposal

## Why

Current `APP_PASSWORD` authentication has four concrete defects that break live features and weaken security: browser `EventSource` SSE log streams fail with `401` because `_auth` cookies are never issued on login; `/api/auth/login` returns the plaintext `APP_PASSWORD` and the frontend stores it in `localStorage`; frontend startup trusts stale `localStorage` tokens and fails open (`open` state) when `/api/auth/check` errors; and invalid logins return HTTP `200` with non-constant-time comparison and no logout endpoint to clear session cookies. Fixing these now establishes a clean, secure management-auth baseline in the `provider-api` worktree before introducing external provider API capabilities.

## What Changes

- **BREAKING**: Replace plaintext `APP_PASSWORD` token/cookie matching with an HMAC-SHA256 derived stateless session token (`v1.<nonce>.<signature>`) derived from `APP_PASSWORD`; plaintext `APP_PASSWORD` is never returned by `/api/auth/login`, never stored in browser storage (`localStorage` or cookies), and no longer accepted directly by `AuthMiddleware`.
- Use constant-time comparison (`hmac.compare_digest`) for both password verification and session token signature verification, and accept case-insensitive `Bearer` scheme prefixes in `Authorization` headers.
- Issue an `HttpOnly`, `SameSite=Lax`, `Path=/api` session cookie (`_auth`) from `POST /api/auth/login` so browser `EventSource` SSE streams (`/api/tasks/{task_id}/logs/stream`), `fetch`, and file downloads authenticate automatically without exposing credentials to JavaScript.
- Return HTTP `401` from `POST /api/auth/login` when the password is incorrect, and add `POST /api/auth/logout` to expire/delete the `_auth` cookie.
- Extend `GET /api/auth/check` to return `{"required": bool, "authenticated": bool}` evaluated against the incoming request credentials.
- Update the React frontend (`App.tsx`, `utils.ts`) to remove browser `localStorage` credential storage (cleaning up any legacy `_auth_token`), rely on the `HttpOnly` cookie session, gate startup on server-verified `authenticated`, show a retryable error state instead of failing open when `/api/auth/check` fails, and expose a logout action when password auth is active.
- **Explicitly Out of Scope**:
  - Path-prefix matching change for `/api` in `AuthMiddleware` (frontend routes never start with `/api`).
  - External `provider-api` API Key authentication (tracked as a separate future change).
  - `CORSMiddleware` configuration changes.

## Capabilities

### New Capabilities
- `app-auth-session`: Stateless password-based session authentication for the management API and Web UI, including derived session tokens, `HttpOnly` cookie issuance/clearing, constant-time verification, SSE authentication, and fail-closed frontend auth bootstrap.

### Modified Capabilities
<!-- None: no existing specs under openspec/specs/. -->

## Impact

- **Backend**: `api/auth.py` (session token derivation/verification, `AuthMiddleware`, `/api/auth/check`, `/api/auth/login`, `/api/auth/logout`).
- **Frontend**: `frontend/src/lib/utils.ts` (remove `localStorage` token headers, rely on same-origin cookies, handle `401` session expiry cleanly), `frontend/src/App.tsx` (startup check with error/retry state, login without persisting plaintext/token to `localStorage`, sidebar logout control when auth is required).
- **Tests**: `tests/test_api_health.py` (update auth tests to match derived token, cookie issuance, `401` login failure, logout, and SSE stream auth) plus dedicated unit/integration tests for auth session security.
- **Dependencies**: None (uses Python stdlib `hmac`, `hashlib`, `secrets`).
