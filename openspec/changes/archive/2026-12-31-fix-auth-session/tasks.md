# Tasks

## 1. Backend Session Token & Auth Endpoints

- [x] 1.1 Implement stateless HMAC-SHA256 session token derivation (`v1.<nonce>.<hex_sig>`), constant-time verification (`hmac.compare_digest`), and case-insensitive `Bearer` extraction in `api/auth.py`; verify via unit tests in `tests/test_api_auth.py` that derived tokens differ from plaintext `APP_PASSWORD`, raw `APP_PASSWORD` is rejected with `401` in both `Authorization` and `_auth` cookie, case-insensitive `bearer` headers pass, and rotating `APP_PASSWORD` immediately invalidates prior tokens.
- [x] 1.2 Update `POST /api/auth/login`, `GET /api/auth/check`, and add `POST /api/auth/logout` in `api/auth.py` so login sets an `HttpOnly`, `SameSite=Lax`, `Path=/api` `_auth` cookie (with `Secure` when HTTPS) and returns HTTP `401` on invalid password, `/api/auth/check` returns `{"required": bool, "authenticated": bool}`, and `/api/auth/logout` clears `_auth`; verify by updating `tests/test_api_health.py` and adding endpoint + SSE (`/api/tasks/{task_id}/logs/stream`) cookie-auth tests in `tests/test_api_auth.py` and running `pytest tests/test_api_health.py tests/test_api_auth.py -v`.

## 2. Frontend Cookie-Based Auth & Fail-Closed Bootstrap

- [x] 2.1 Refactor `frontend/src/lib/utils.ts` to remove `localStorage` token storage and `Authorization` header injection, clear legacy `_auth_token` from `localStorage`, pass `credentials: 'same-origin'` in `apiFetch`/`apiDownload`, and trigger clean `401` recovery without storing credentials in JS; verify with `cd frontend && npm run lint`.
- [x] 2.2 Update `frontend/src/App.tsx` so startup calls `GET /api/auth/check` with `credentials: 'same-origin'`, uses server-returned `required` and `authenticated` (removing legacy `_auth_token`), renders a retryable error screen instead of failing open when `/api/auth/check` fails, logs in via `POST /api/auth/login` without writing tokens to `localStorage`, and provides a sidebar logout button calling `POST /api/auth/logout` when password auth is active; verify with `cd frontend && npm run lint && npm run build`.

## 3. End-to-End Verification

- [x] 3.1 Run the full backend test suite (`pytest`, including `tests/test_architecture_layers.py`) and frontend checks (`cd frontend && npm test && npm run lint && npm run build`) in `.worktree/provider-api`, confirming all tests pass with zero layer violations.
