# Design

## Context

See `proposal.md` for motivation and scope.

Current architecture constraints:
- `api/auth.py` owns both `AuthMiddleware` and the `/api/auth` router, mounted in `main.py` inside `CORSMiddleware`.
- `tests/test_architecture_layers.py` enforces that `api/` only imports `api` and `app` (plus stdlib / third-party packages), with zero imports from `db/` or `core/`. Keeping session token verification stateless in `api/auth.py` requires no DB schema changes and preserves layer boundaries.
- In production, FastAPI serves the compiled SPA from `static/` on the same origin as `/api`; in local development, Vite proxies `/api` to `http://localhost:8000` (also same-origin for the browser).
- Repository policy (`AGENTS.md`): backward compatibility is explicitly NOT required; remove legacy plaintext-token and `localStorage` credential handling directly rather than keeping fallback shims.

## Goals / Non-Goals

**Goals:**
- Ensure plaintext `APP_PASSWORD` is never returned by `/api/auth/login`, never stored in browser cookies or `localStorage`, and never accepted directly as a session credential.
- Enable seamless authentication for browser `EventSource` SSE streams (`/api/tasks/{task_id}/logs/stream`), `fetch`, and file downloads via an `HttpOnly` cookie.
- Make credential validation constant-time and case-insensitive on the `Bearer` scheme.
- Ensure frontend auth bootstrap verifies live session validity and fails closed when `/api/auth/check` fails.
- Support explicit logout via `POST /api/auth/logout` and clean `401` recovery.

**Non-Goals:**
- Changing the `/api` prefix check in `AuthMiddleware` (frontend routes never begin with `/api`).
- Introducing multi-user accounts, database-backed sessions, or API keys for external `provider-api` consumers.
- Modifying `CORSMiddleware` configuration.

## Decisions

### 1. Stateless HMAC-Derived Session Token Format
- **Choice**: Issue tokens in the format `v1.<nonce>.<hex_sig>`, where:
  - `nonce = secrets.token_urlsafe(16)` (unique per login)
  - `hex_sig = hmac.new(password.encode("utf-8"), f"any-auto-register:auth-session:v1:{nonce}".encode("utf-8"), hashlib.sha256).hexdigest()`
- **Verification**:
  - Split token into 3 `.`-delimited parts, assert version is `v1` and `nonce` / `hex_sig` are non-empty, recompute expected HMAC using current `_get_password()`, and compare via `hmac.compare_digest(expected, provided)`.
  - Password comparison in `/api/auth/login` also uses `hmac.compare_digest(body.password, password)`.
- **Rationale**:
  - Plaintext `APP_PASSWORD` never leaves the server; every login generates a distinct opaque token.
  - Zero server-side state or DB tables; sessions survive backend restarts as long as `APP_PASSWORD` is unchanged and are immediately invalidated if `APP_PASSWORD` changes.
  - Zero new dependencies (Python stdlib `hmac`, `hashlib`, `secrets`).
- **Alternatives considered**:
  - *In-memory random session store*: Lost on every restart/reload (`uvicorn --reload`), breaking developer UX.
  - *SQLite session table*: Overkill for single-password local/self-hosted auth and would require adding a DB model and app-layer service just to keep `api/` off `db/`.
  - *Static deterministic hash of `APP_PASSWORD`*: Every login produces the exact same string; adding a per-login nonce costs ~3 lines and avoids static token reuse.

### 2. Cookie-First Browser Auth + Bearer Token for Non-Browser Clients
- **Choice**:
  - `POST /api/auth/login` sets cookie `_auth=<session_token>` with `httponly=True`, `samesite="lax"`, `path="/api"`, and `secure=(request.url.scheme == "https" or request.headers.get("x-forwarded-proto") == "https")`, and also returns `{"ok": True, "token": session_token}` in the JSON body for non-browser clients (`curl`, scripts, tests).
  - `AuthMiddleware` and a shared `_is_authenticated(request, password)` helper accept either:
    1. `Authorization` header whose scheme is `bearer` (case-insensitive) followed by a valid session token, OR
    2. `_auth` cookie containing a valid session token.
  - Frontend (`utils.ts` and `App.tsx`) stops storing any token in `localStorage` (removes `_auth_token` on startup/logout/401 to clean up legacy browsers) and sends requests with `credentials: 'same-origin'`, letting the browser attach `_auth` automatically for `fetch`, `apiDownload`, and `EventSource`.
- **Rationale**:
  - Solves SSE (`EventSource`) authentication natively without putting credentials into query strings (which leak into server logs and browser history).
  - Prevents XSS from reading the session token via `document.cookie` or `localStorage`.
  - Keeps programmatic API access ergonomic via `POST /api/auth/login` → `Authorization: Bearer <token>`.
- **Alternatives considered**:
  - *Pass token via SSE query param `?token=...`*: Leaks tokens in access logs and still requires exposing tokens to JS in `localStorage`.

### 3. Login Error Semantics & Logout Endpoint
- **Choice**:
  - `POST /api/auth/login` returns `JSONResponse({"ok": False, "error": "密码错误"}, status_code=401)` on password mismatch.
  - Add `POST /api/auth/logout` returning `{"ok": True}` and calling `response.delete_cookie("_auth", path="/api", httponly=True, samesite="lax")`.
  - In `App.tsx`, when `authState === 'authed'` (i.e. `required` was `true`), show a logout button in the sidebar footer that calls `POST /api/auth/logout` and switches `authState` to `'locked'`.
- **Rationale**:
  - Because `_auth` is `HttpOnly`, browser JavaScript cannot clear it directly; a backend logout endpoint is required both for user-initiated sign-out and to cleanly reset stale cookies.
  - Returning HTTP `401` on bad credentials matches standard REST conventions while preserving the `{"ok": false, "error": "..."}` JSON body for the login form.

### 4. Fail-Closed Frontend Startup Auth Check
- **Choice**:
  - `GET /api/auth/check` uses the same `_is_authenticated(request, password)` helper and returns `{"required": bool(password), "authenticated": (not password) or _is_authenticated(request, password)}`.
  - `App.tsx` models `authState` as `'loading' | 'open' | 'locked' | 'authed' | 'error'`:
    - `required === false` → `'open'`
    - `required === true && authenticated === true` → `'authed'`
    - `required === true && authenticated === false` → `'locked'`
    - Non-OK response or network error → `'error'` with a retry button that re-runs `/api/auth/check`.
  - On startup, clear any legacy `localStorage.removeItem('_auth_token')`.
- **Rationale**:
  - Eliminates the flash-of-protected-UI and reload loop when `APP_PASSWORD` changes.
  - Prevents transient backend errors from silently treating a password-protected instance as `'open'`.

## Risks / Trade-offs

- **[Risk] Stateless tokens cannot be individually revoked server-side before `APP_PASSWORD` changes** → Mitigation: Logout deletes the browser's `HttpOnly` cookie; rotating `APP_PASSWORD` immediately invalidates every issued token across all clients.
- **[Risk] Cross-origin browser deployment using custom `VITE_API_BASE` without Vite proxy** → Mitigation: Same-origin (production static mount and Vite `/api` proxy) is the supported browser deployment model; non-browser cross-origin clients use `Authorization: Bearer <session_token>` unaffected by cookies or CORS.
- **[Risk] `Secure` cookie attribute over plain local HTTP** → Mitigation: Set `secure` dynamically only when the request arrives over HTTPS (`request.url.scheme == "https"` or `x-forwarded-proto == "https"`), so local `http://127.0.0.1:8000` and `http://localhost:5173` continue to store and transmit `_auth`.
- **[Risk] Breaking change for existing callers passing raw `APP_PASSWORD` in `Authorization: Bearer`** → Mitigation: Intentional per user requirement and `AGENTS.md` (no backward-compatibility shims); update tests (`tests/test_api_health.py`) to login first and assert raw `APP_PASSWORD` is rejected with `401`.
