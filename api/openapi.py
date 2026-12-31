from http import HTTPStatus

from fastapi import FastAPI, routing
from fastapi.openapi.utils import get_openapi

from api.schemas import V1ErrorResponse

# FastAPI versions with lazy router inclusion expose prefixed paths via route contexts.
iter_routes = getattr(routing, "iter_route_contexts", iter)

_PUBLIC_OPERATIONS = {
    ("/api/health", "get"),
    ("/api/ready", "get"),
    ("/api/auth/session", "get"),
    ("/api/auth/session", "post"),
    ("/api/auth/session", "delete"),
}


def _domain_openapi(app: FastAPI, prefix: str) -> dict:
    excluded = {"/v1/openapi.json", "/v1/docs", "/api/openapi.json"}
    routes = [
        route
        for route in iter_routes(app.routes)
        if route.path and route.path.startswith(prefix) and route.path not in excluded
    ]
    return get_openapi(
        title=app.title, version=app.version, openapi_version="3.1.0", routes=routes,
    )


def _provider_errors(path: str, scope: str) -> tuple[int, ...]:
    if scope == "providers":
        return ()
    if scope == "proxy":
        return (503,)
    if scope in {"captcha", "vision"}:
        return (501, 502, 503, 504)
    if "{mailbox_id}" in path:
        return (404, 501, 502, 504)
    if "{activation_id}" in path:
        return (404, 502, 504) if path.endswith("/wait-code") else (404, 502)
    return (502, 503)


def build_v1_openapi(app: FastAPI) -> dict:
    spec = _domain_openapi(app, "/v1/")
    components = spec.setdefault("components", {})
    components["securitySchemes"] = {
        "ApiKeyAuth": {"type": "apiKey", "in": "header", "name": "X-API-Key"},
        "BearerApiKeyAuth": {"type": "http", "scheme": "bearer"},
    }
    schemas = components.setdefault("schemas", {})
    schemas["V1ErrorResponse"] = V1ErrorResponse.model_json_schema()
    # The v1 validation handler returns 400 in the gateway's error format.
    schemas.pop("HTTPValidationError", None)
    schemas.pop("ValidationError", None)
    for path, operations in spec["paths"].items():
        domain = path.split("/", 3)[2]
        scope = "proxy" if domain == "proxies" else domain
        scope_note = (
            "Scope: results are filtered by the API key's scopes."
            if scope == "providers" else f"Scope: {scope} (or *)."
        )
        for operation in operations.values():
            operation["security"] = [{"ApiKeyAuth": []}, {"BearerApiKeyAuth": []}]
            description = operation.get("description", "")
            if "scope" not in description.lower():
                operation["description"] = f"{description}\n\n{scope_note}".strip()
            responses = operation["responses"]
            responses.pop("422", None)
            for status in (400, 401, 403, 413, 500, *_provider_errors(path, scope)):
                responses.setdefault(str(status), {"description": HTTPStatus(status).phrase})
            for status, response in responses.items():
                response.setdefault("headers", {})["X-Request-Id"] = {"schema": {"type": "string"}}
                if status.startswith(("4", "5")):
                    media = response.setdefault("content", {}).setdefault("application/json", {})
                    media["schema"] = {"$ref": "#/components/schemas/V1ErrorResponse"}
    return spec


def build_api_openapi(app: FastAPI) -> dict:
    spec = _domain_openapi(app, "/api/")
    spec.setdefault("components", {})["securitySchemes"] = {
        "SessionCookieAuth": {"type": "apiKey", "in": "cookie", "name": "_auth"},
        "SessionBearerAuth": {"type": "http", "scheme": "bearer"},
    }
    for path, operations in spec["paths"].items():
        for method, operation in operations.items():
            if (path, method) in _PUBLIC_OPERATIONS:
                operation["security"] = []
            else:
                operation["security"] = [{"SessionCookieAuth": []}, {"SessionBearerAuth": []}]
    return spec
