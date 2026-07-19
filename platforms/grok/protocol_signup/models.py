from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(slots=True)
class SignupMetadata:
    signup_url: str
    next_action: str
    router_state_tree: str
    turnstile_sitekey: str
    fetched_at: float
    build_id: str = ""
    generation: int = 0


@dataclass(slots=True)
class TransportResponse:
    status_code: int
    headers: dict[str, str] = field(default_factory=dict)
    set_cookies: list[str] = field(default_factory=list)
    body: bytes = b""
    url: str = ""

    @property
    def text(self) -> str:
        return self.body.decode("utf-8", "replace")


@dataclass(slots=True)
class GrpcResult:
    ok: bool
    http_status: int
    grpc_status: int | None
    messages: list[list[dict[str, Any]]] = field(default_factory=list)
    trailers: dict[str, str] = field(default_factory=dict)
    raw: bytes = b""

    @property
    def first_message(self) -> list[dict[str, Any]]:
        return self.messages[0] if self.messages else []


@dataclass(slots=True)
class SignupResponse:
    ok: bool
    http_status: int
    rsc_body: str = ""
    set_cookies: list[str] = field(default_factory=list)
    error_code: str | None = None


@dataclass(slots=True)
class SsoCredentials:
    sso: str
    sso_rw: str
    source: str


@dataclass(slots=True)
class ProtocolEvent:
    stage: str
    message: str
    elapsed_ms: int | None = None
    detail: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class ProtocolRegistrationResult:
    email: str
    password: str
    given_name: str
    family_name: str
    sso: str
    sso_rw: str
    metadata: dict[str, Any] = field(default_factory=dict)
