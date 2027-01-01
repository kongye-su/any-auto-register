# openapi-documentation Specification

## Purpose

Defines the code-driven OpenAPI 3.1 (OAS) documentation system that separates external API-key `/v1/*` service contracts from internal `/api/*` management reference docs, exposes split runtime OpenAPI JSON endpoints, and enforces automated drift prevention against the live application.

## Requirements

### Requirement: Repository maintains two separate OpenAPI 3.1 YAML specifications under docs/
The repository SHALL maintain two committed OpenAPI 3.1.0 YAML documents under `docs/`: `docs/openapi-v1.yaml` covering exclusively external API-key `/v1/*` provider services, and `docs/openapi-api.yaml` covering exclusively non-`/v1` management endpoints under `/api/*`. Neither specification SHALL include routes from the other surface or the SPA catch-all route.

#### Scenario: External v1 specification contains only /v1 routes and API key security schemes
- **WHEN** `docs/openapi-v1.yaml` is parsed as OpenAPI 3.1
- **THEN** every path starts with `/v1/`
- **AND** `components.securitySchemes` defines `ApiKeyAuth` (`X-API-Key`) and `BearerApiKeyAuth` (`Authorization: Bearer`)
- **AND** every operation documents its typed request body (if any), typed success response schema, `X-Request-Id` header, and structured `V1ErrorResponse` error responses (`400`, `401`, `403`, and applicable `404`/`413`/`501`/`502`/`503`/`504`)

#### Scenario: Reference API specification contains only /api routes and session security schemes
- **WHEN** `docs/openapi-api.yaml` is parsed as OpenAPI 3.1
- **THEN** every path starts with `/api/`
- **AND** `components.securitySchemes` defines management cookie (`_auth`) and session Bearer authentication
- **AND** public endpoints (`GET /api/health`, `GET /api/ready`, `GET/POST/DELETE /api/auth/session`) mark security as optional/empty while protected endpoints reference management authentication

### Requirement: FastAPI runtime exposes split OpenAPI JSON endpoints for v1 and management APIs
The running backend application SHALL expose separate OpenAPI 3.1 JSON schemas at `GET /v1/openapi.json` (matching `docs/openapi-v1.yaml`) and `GET /api/openapi.json` (matching `docs/openapi-api.yaml`), along with domain-scoped interactive Swagger UI pages at `GET /v1/docs` and `GET /api/docs`. `GET /v1/openapi.json` and `GET /v1/docs` SHALL be readable without consuming an API key audit call and SHALL NOT leak management routes or secrets. All operations, tags, security schemes, and schema fields in both specifications SHALL carry Chinese descriptions for direct use in API tooling.

#### Scenario: Runtime split OpenAPI JSON endpoints return domain-scoped schemas
- **WHEN** a client requests `GET /v1/openapi.json`, `GET /v1/docs`, `GET /api/openapi.json`, and `GET /api/docs`
- **THEN** `/v1/openapi.json` returns valid OpenAPI 3.1 JSON containing only `/v1/*` paths with Chinese summaries and field descriptions, and `/v1/docs` renders Swagger UI referencing `/v1/openapi.json` without API key auth or audit logs
- **AND** `/api/openapi.json` returns valid OpenAPI 3.1 JSON containing only `/api/*` paths, and `/api/docs` renders Swagger UI referencing `/api/openapi.json` protected by management session authentication when `APP_PASSWORD` is configured

### Requirement: OpenAPI specifications are deterministically exported from code and protected by drift tests
The project SHALL provide an export command (`scripts/export_openapi.py`) that deterministically generates both `docs/openapi-v1.yaml` and `docs/openapi-api.yaml` from the live FastAPI route definitions. An automated test suite SHALL verify that both committed YAML files conform to OpenAPI 3.1 structure (typed schemas, summaries, tags, and security schemes) and exactly match freshly exported schemas.

#### Scenario: Drift test fails when routes or schemas change without regenerating docs
- **WHEN** a backend route path, HTTP method, request model, or response model changes without re-running `scripts/export_openapi.py`
- **THEN** the automated OpenAPI drift test fails with a clear diff indicating which specification (`docs/openapi-v1.yaml` or `docs/openapi-api.yaml`) is out of sync

#### Scenario: Export script produces stable diffs across repeated runs
- **WHEN** `scripts/export_openapi.py` is executed twice consecutively without code changes
- **THEN** both `docs/openapi-v1.yaml` and `docs/openapi-api.yaml` are byte-for-byte identical
