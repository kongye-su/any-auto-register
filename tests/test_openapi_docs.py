import re
import subprocess
import sys
from pathlib import Path

import pytest
import yaml
from fastapi import FastAPI
from fastapi.openapi.models import OpenAPI
from fastapi.testclient import TestClient
from sqlmodel import Session, select

from api.openapi import build_api_openapi, build_v1_openapi, iter_routes
from api.schemas import V1ErrorResponse
from db.database import ApiCallLogModel, engine
from main import app

ROOT = Path(__file__).resolve().parents[1]
BUILDERS = {"v1": build_v1_openapi, "api": build_api_openapi}


def find_shadowed_routes(app: FastAPI) -> list[tuple[str, str, str]]:
    """Return (path, method, earlier matching path) in registration order."""
    previous = []
    shadowed = []
    for route in iter_routes(app.routes):
        if not getattr(route, "methods", None):
            continue
        for earlier in previous:
            if earlier.path_regex.fullmatch(route.path):
                for method in sorted(earlier.methods & route.methods):
                    shadowed.append((route.path, method, earlier.path))
        previous.append(route)
    return shadowed


def test_route_shadowing():
    sample = FastAPI()
    sample.get("/tasks/{task_id}")(lambda: None)
    sample.post("/tasks/logs")(lambda: None)
    sample.get("/tasks/logs")(lambda: None)
    assert find_shadowed_routes(sample) == [("/tasks/logs", "GET", "/tasks/{task_id}")]
    assert not find_shadowed_routes(app)


@pytest.mark.parametrize("domain", BUILDERS)
def test_domain_contract_and_drift(domain):
    spec = BUILDERS[domain](app)
    assert OpenAPI.model_validate(spec).openapi == "3.1.0"
    expected = {
        (path, method)
        for path, methods in app.openapi()["paths"].items()
        if path.startswith(f"/{domain}/")
        for method in methods
    }
    actual = {(path, method) for path, methods in spec["paths"].items() for method in methods}
    assert actual and actual == expected
    assert f"/{domain}/openapi.json" not in spec["paths"]
    assert "/v1/docs" not in spec["paths"]
    document = ROOT / "docs" / f"openapi-{domain}.yaml"
    assert document.exists(), f"{document} is missing. Run scripts/export_openapi.py"
    saved = yaml.safe_load(document.read_text(encoding="utf-8"))
    assert saved == spec, f"{document} is out of sync. Run scripts/export_openapi.py --only {domain}"
    for path, method in actual:
        operation = spec["paths"][path][method]
        assert operation["summary"] and operation["tags"]
        assert re.search(r"[\u4e00-\u9fff]", operation["summary"]), (method, path, operation["summary"])
        for status, response in operation["responses"].items():
            content = response.get("content", {})
            if status.startswith("2") and "application/json" in content:
                schema = content["application/json"].get("schema") or {}
                assert any(key in schema for key in ("$ref", "type", "anyOf", "oneOf", "allOf")), (
                    method, path, status, schema,
                )


def test_frontend_api_paths_match_openapi():
    api_spec = yaml.safe_load((ROOT / "docs" / "openapi-api.yaml").read_text(encoding="utf-8"))
    patterns = [
        re.compile("^" + re.sub(r"\{[^}]+\}", r"[^/]+", path) + "$")
        for path in api_spec["paths"]
    ]

    def _matches(raw_path: str) -> bool:
        clean = raw_path.split("?", 1)[0]
        if not (clean == "/api" or clean.startswith("/api/")):
            clean = "/api" + ("" if clean.startswith("/") else "/") + clean
        return any(rx.match(clean) for rx in patterns)

    unmatched = []
    for file in sorted((ROOT / "frontend" / "src").rglob("*.ts*")):
        text = file.read_text(encoding="utf-8")
        for pattern in (
            r"""(?:apiFetch|apiDownload)\(\s*(['"`])(/[^'"`\n]*?)\1(?!\s*\+)""",
            r"""fetch\(\s*API\s*\+\s*(['"`])(/[^'"`\n]*?)\1(?!\s*\+)""",
            r"""EventSource\(\s*`\$\{API_BASE\}(/[^`\n]*?)`""",
        ):
            for match in re.finditer(pattern, text):
                raw = match.group(match.lastindex)
                normalized = re.sub(r"\$\{[^}]+\}", "placeholder", raw)
                if not _matches(normalized):
                    unmatched.append((file.relative_to(ROOT).as_posix(), raw))

    seed_text = (ROOT / "db" / "provider_definitions_repository.py").read_text(encoding="utf-8")
    for match in re.finditer(r'"asyncUrl":\s*"(/[^"]+)"', seed_text):
        if not _matches(match.group(1)):
            unmatched.append(("db/provider_definitions_repository.py", match.group(1)))

    assert not unmatched, f"Frontend/seed paths missing from docs/openapi-api.yaml: {unmatched}"


def test_schema_and_spa_routes_are_excluded():
    sample = FastAPI()
    for path in ("/v1/docs", "/v1/openapi.json", "/api/docs", "/api/openapi.json", "/{full_path:path}"):
        sample.get(path)(lambda: None)
    assert build_v1_openapi(sample)["paths"] == {}
    assert build_api_openapi(sample)["paths"] == {}


def test_v1_security_scopes_and_responses():
    spec = build_v1_openapi(app)
    schemes = spec["components"]["securitySchemes"]
    assert set(schemes) == {"ApiKeyAuth", "BearerApiKeyAuth"}
    assert schemes["ApiKeyAuth"]["type"] == "apiKey"
    assert schemes["ApiKeyAuth"]["in"] == "header"
    assert schemes["ApiKeyAuth"]["name"] == "X-API-Key"
    assert schemes["BearerApiKeyAuth"]["type"] == "http"
    assert schemes["BearerApiKeyAuth"]["scheme"] == "bearer"
    assert all(re.search(r"[\u4e00-\u9fff]", scheme.get("description", "")) for scheme in schemes.values())
    schemas = spec["components"]["schemas"]
    assert schemas["V1ErrorResponse"] == V1ErrorResponse.model_json_schema()
    assert "LoginRequest" not in schemas
    for path, methods in spec["paths"].items():
        for operation in methods.values():
            assert operation["security"] == [{"ApiKeyAuth": []}, {"BearerApiKeyAuth": []}]
            assert "scope" in operation["description"].lower(), path
            responses = operation["responses"]
            assert {"400", "401", "403", "413"} <= responses.keys()
            assert "422" not in responses
            for status, response in responses.items():
                assert response["headers"]["X-Request-Id"]["schema"]["type"] == "string"
                if status.startswith(("4", "5")):
                    assert response["content"]["application/json"]["schema"] == {
                        "$ref": "#/components/schemas/V1ErrorResponse"
                    }
    wait = spec["paths"]["/v1/mailbox/accounts/{mailbox_id}/wait-link"]["post"]
    assert "mailbox" in wait["description"]
    assert {"404", "501", "502", "504"} <= wait["responses"].keys()
    assert "503" in spec["paths"]["/v1/mailbox/accounts"]["post"]["responses"]


def test_management_security():
    spec = build_api_openapi(app)
    schemes = spec["components"]["securitySchemes"]
    assert set(schemes) == {"SessionCookieAuth", "SessionBearerAuth"}
    assert schemes["SessionCookieAuth"]["type"] == "apiKey"
    assert schemes["SessionCookieAuth"]["in"] == "cookie"
    assert schemes["SessionCookieAuth"]["name"] == "_auth"
    assert schemes["SessionBearerAuth"]["type"] == "http"
    assert schemes["SessionBearerAuth"]["scheme"] == "bearer"
    assert all(re.search(r"[\u4e00-\u9fff]", scheme.get("description", "")) for scheme in schemes.values())
    protected = [{"SessionCookieAuth": []}, {"SessionBearerAuth": []}]
    public = {"/api/health", "/api/ready", "/api/auth/session"}
    for path, methods in spec["paths"].items():
        for operation in methods.values():
            assert operation["security"] == ([] if path in public else protected), path

    sample = FastAPI()
    for method in ("GET", "POST", "DELETE", "PATCH"):
        sample.add_api_route("/api/auth/session", lambda: None, methods=[method])
    session = build_api_openapi(sample)["paths"]["/api/auth/session"]
    for method in ("get", "post", "delete"):
        assert session[method]["security"] == []
    assert session["patch"]["security"] == protected


def test_v1_schema_is_public_and_unaudited(monkeypatch):
    monkeypatch.setenv("APP_PASSWORD", "docs-test-password")
    client = TestClient(app)
    response = client.get("/v1/openapi.json")
    assert response.status_code == 200
    assert response.json() == build_v1_openapi(app)
    assert "docs-test-password" not in response.text
    docs = client.get("/v1/docs")
    assert docs.status_code == 200
    assert "/v1/openapi.json" in docs.text
    with Session(engine) as session:
        assert session.exec(select(ApiCallLogModel)).first() is None
    assert client.get("/v1/providers").status_code == 401


def test_management_schema_uses_session_auth(monkeypatch):
    client = TestClient(app)
    monkeypatch.delenv("APP_PASSWORD", raising=False)
    response = client.get("/api/openapi.json")
    assert response.status_code == 200
    assert response.json() == build_api_openapi(app)
    docs = client.get("/api/docs")
    assert docs.status_code == 200
    assert "/api/openapi.json" in docs.text
    monkeypatch.setenv("APP_PASSWORD", "docs-test-password")
    assert client.get("/api/openapi.json").status_code == 401
    assert client.get("/api/docs").status_code == 401
    login = client.post(app.url_path_for("auth_login"), json={"password": "docs-test-password"})
    assert login.is_success
    authenticated = client.get("/api/openapi.json")
    assert authenticated.status_code == 200
    assert authenticated.json() == response.json()
    authenticated_docs = client.get("/api/docs")
    assert authenticated_docs.status_code == 200
    assert "/api/openapi.json" in authenticated_docs.text


def test_deterministic_export(tmp_path):
    script = ROOT / "scripts" / "export_openapi.py"
    for directory in (tmp_path / "first", tmp_path / "second"):
        subprocess.run([sys.executable, str(script), "--output-dir", str(directory)], check=True)
    for domain, build in BUILDERS.items():
        name = f"openapi-{domain}.yaml"
        data = (tmp_path / "first" / name).read_bytes()
        assert data.endswith(b"\n")
        assert data == (tmp_path / "second" / name).read_bytes()
        assert yaml.safe_load(data) == build(app)
