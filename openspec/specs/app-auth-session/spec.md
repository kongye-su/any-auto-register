# app-auth-session Specification

## Purpose

Defines stateless password-based session authentication for the management API and Web UI, ensuring plaintext passwords never reach browser storage, SSE streams authenticate reliably via `HttpOnly` cookies, and frontend startup fails closed on invalid or unreachable authentication checks.

## Requirements

### Requirement: Password login issues an opaque session credential and HttpOnly cookie
When `APP_PASSWORD` is configured, `POST /api/auth/session` SHALL verify the password in constant time and issue an opaque derived session token (never the plaintext password) in the JSON response and in an `HttpOnly`, `SameSite=Lax`, `Path=/api` cookie named `_auth`, returning HTTP `201`. When `APP_PASSWORD` is unset, session creation SHALL succeed without a password.

#### Scenario: Successful login with password enabled
- **WHEN** `APP_PASSWORD` is set and a client submits `POST /api/auth/session` with the matching password
- **THEN** the response status is `201`
- **AND** the JSON body contains `ok: true` and a non-empty `token` whose value is not equal to `APP_PASSWORD`
- **AND** the response includes a `Set-Cookie` header setting `_auth` to that session token with `HttpOnly`, `SameSite=Lax`, and `Path=/api`

#### Scenario: Invalid password is rejected with HTTP 401
- **WHEN** `APP_PASSWORD` is set and a client submits `POST /api/auth/session` with a wrong or empty password
- **THEN** the response status is `401`
- **AND** the JSON body contains `ok: false` and an error message
- **AND** no `_auth` cookie is set

#### Scenario: Login when password protection is disabled
- **WHEN** `APP_PASSWORD` is unset or whitespace-only and a client calls `POST /api/auth/session`
- **THEN** the response status is `200` with `{"ok": true}`

### Requirement: Plaintext password is never accepted as a session credential or stored in the browser
When `APP_PASSWORD` is configured, protected `/api/*` endpoints SHALL accept only a valid derived session token via the `_auth` cookie or a case-insensitive `Authorization: Bearer` header, rejecting the raw `APP_PASSWORD` with HTTP `401`. The Web UI SHALL NOT store passwords or session tokens in `localStorage` or `sessionStorage` and SHALL remove any legacy `_auth_token` entry.

#### Scenario: Plaintext password rejected as Bearer token and cookie
- **WHEN** `APP_PASSWORD` is set and a client requests a protected `/api/*` endpoint with `Authorization: Bearer <APP_PASSWORD>` or cookie `_auth=<APP_PASSWORD>`
- **THEN** the server responds with HTTP `401` and `{"detail": "Unauthorized"}`

#### Scenario: Valid session token accepted via case-insensitive Bearer header
- **WHEN** `APP_PASSWORD` is set and a client requests a protected `/api/*` endpoint with `Authorization: bearer <session_token>` or `Authorization: Bearer <session_token>` obtained from `POST /api/auth/session`
- **THEN** the server allows the request through to the route handler

#### Scenario: Valid session cookie authenticates SSE log stream
- **WHEN** `APP_PASSWORD` is set and a browser with the `_auth` cookie obtained from `POST /api/auth/session` opens an `EventSource` connection to `/api/tasks/{task_id}/events/stream` without an `Authorization` header
- **THEN** the server authenticates the request via the `_auth` cookie and streams events instead of returning `401`

#### Scenario: Rotating APP_PASSWORD immediately invalidates existing sessions
- **WHEN** a client holds a previously valid session token and `APP_PASSWORD` is changed to a different value
- **THEN** subsequent requests using the old session token in either `Authorization` or `_auth` cookie receive HTTP `401`

#### Scenario: Public endpoints remain accessible without authentication
- **WHEN** `APP_PASSWORD` is set and an unauthenticated client calls `GET /api/health`, `GET /api/ready`, `GET /api/auth/session`, `POST /api/auth/session`, or `DELETE /api/auth/session`
- **THEN** the authentication middleware does not block the request

### Requirement: Logout clears the browser session cookie
The system SHALL expose `DELETE /api/auth/session` as an accessible endpoint that clears the `_auth` cookie at `Path=/api` and returns HTTP `200` with `{"ok": true}`.

#### Scenario: Logout clears session cookie and revokes browser access
- **WHEN** an authenticated browser calls `DELETE /api/auth/session`
- **THEN** the response status is `200` with `{"ok": true}` and includes a `Set-Cookie` header expiring `_auth` at `Path=/api`
- **AND** subsequent requests from that browser to protected `/api/*` endpoints receive HTTP `401`

### Requirement: Auth check reports both protection requirement and current session validity
`GET /api/auth/session` SHALL return `{"required": <bool>, "authenticated": <bool>}`. When `APP_PASSWORD` is unset, `required` SHALL be `false` and `authenticated` SHALL be `true`. When `APP_PASSWORD` is set, `required` SHALL be `true`, and `authenticated` SHALL be `true` if and only if the request carries a valid derived session token via `_auth` cookie or `Authorization: Bearer`.

#### Scenario: Unauthenticated check when password is enabled
- **WHEN** `APP_PASSWORD` is set and a client without valid credentials calls `GET /api/auth/session`
- **THEN** the response status is `200` with `{"required": true, "authenticated": false}`

#### Scenario: Authenticated check when password is enabled
- **WHEN** `APP_PASSWORD` is set and a client with a valid `_auth` cookie or Bearer session token calls `GET /api/auth/session`
- **THEN** the response status is `200` with `{"required": true, "authenticated": true}`

#### Scenario: Check when password is disabled
- **WHEN** `APP_PASSWORD` is unset and a client calls `GET /api/auth/session`
- **THEN** the response status is `200` with `{"required": false, "authenticated": true}`

### Requirement: Web UI fails closed on startup auth checks and handles session expiry cleanly
On startup, the Web UI SHALL call `GET /api/auth/session`, enter the app only when `required` is `false` or `authenticated` is `true`, and show a retryable error screen if the check fails. When password protection is active and authenticated, the Web UI SHALL provide a logout control calling `DELETE /api/auth/session`.

#### Scenario: Stale session does not flash protected UI
- **WHEN** `APP_PASSWORD` has changed since the browser's last visit and the user opens the Web UI
- **THEN** `GET /api/auth/session` returns `{"required": true, "authenticated": false}` and the Web UI displays the login screen directly

#### Scenario: Auth check network failure fails closed
- **WHEN** the backend is unreachable or returns HTTP `500` for `GET /api/auth/session`
- **THEN** the Web UI displays an error screen with a retry button and does not render the protected shell

#### Scenario: Protected API returns 401 during active session
- **WHEN** a protected `fetch` or download call receives HTTP `401`
- **THEN** the Web UI clears any legacy `localStorage` `_auth_token`, triggers session logout/reload back to the login screen, and rejects the request promise
