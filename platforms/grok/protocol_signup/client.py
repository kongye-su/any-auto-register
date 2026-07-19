from __future__ import annotations

import json
import re
import secrets
import string
import time
import uuid
from collections.abc import Callable
from typing import Any

from . import grpc_web
from .errors import GrokProtocolError
from .models import (
    GrpcResult,
    ProtocolEvent,
    ProtocolRegistrationResult,
    SignupMetadata,
    SignupResponse,
)
from .signup_metadata import SignupMetadataCache, parse_signup_metadata
from .sso import SsoExtractor, parse_cookie_header
from .transport import GrokProtocolTransport

ACCOUNTS_ORIGIN = "https://accounts.x.ai"
HOME_URL = "https://console.x.ai/home"
SIGNUP_URL = f"{ACCOUNTS_ORIGIN}/sign-up?redirect=grok-com"
SIGNIN_URL = f"{ACCOUNTS_ORIGIN}/sign-in?redirect=grok-com"
CREATE_CODE_RPC = f"{ACCOUNTS_ORIGIN}/auth_mgmt.AuthManagement/CreateEmailValidationCode"
VERIFY_CODE_RPC = f"{ACCOUNTS_ORIGIN}/auth_mgmt.AuthManagement/VerifyEmailValidationCode"
CREATE_SESSION_RPC = f"{ACCOUNTS_ORIGIN}/auth_mgmt.AuthManagement/CreateSession"
CONNECT_VERSION = "connect-es/2.1.1"

_RECOVERABLE_FULL_REFRESH = {"turnstile_rejected", "otp_invalid", "otp_expired"}
_PASSWORD_FALLBACK_CODES = {
    "account_already_exists",
    "signup_transport_uncertain",
    "signup_transport_error",
}


def _random_name(length: int = 6) -> str:
    return "".join(secrets.choice(string.ascii_lowercase) for _ in range(length)).capitalize()


def _normalize_otp(value: str) -> str:
    code = str(value or "").strip().upper().replace("-", "").replace(" ", "")
    if not re.fullmatch(r"[A-Z0-9]{6}", code):
        raise GrokProtocolError(
            "invalid email verification code shape",
            stage="wait_otp",
            code="otp_invalid_shape",
        )
    return code


def _encode_create_session_request(email: str, password: str, turnstile_token: str) -> bytes:
    email_password = grpc_web.encode_string(1, email) + grpc_web.encode_string(2, password)
    credentials = grpc_web.encode_bytes(1, email_password)
    request = grpc_web.encode_bytes(1, credentials)
    anti_abuse = grpc_web.encode_string(1, turnstile_token) + grpc_web.encode_string(2, "")
    return request + grpc_web.encode_bytes(4, anti_abuse)


def _find_jwt(fields: list[dict[str, Any]]) -> str:
    for field in fields:
        if field.get("type") == "string":
            value = str(field.get("value") or "")
            if value.startswith("eyJ") and value.count(".") == 2:
                return value
        if field.get("type") == "bytes" and field.get("hex"):
            try:
                nested = grpc_web.decode_message(bytes.fromhex(str(field["hex"])))
            except Exception:
                continue
            if token := _find_jwt(nested):
                return token
    return ""


class GrokProtocolClient:
    def __init__(
        self,
        *,
        transport_factory: Callable[[], Any] | None = None,
        metadata_cache: SignupMetadataCache | None = None,
        sso_extractor: SsoExtractor | None = None,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self.transport_factory = transport_factory or GrokProtocolTransport
        self.metadata_cache = metadata_cache or SignupMetadataCache()
        self.sso_extractor = sso_extractor or SsoExtractor()
        self.clock = clock

    @staticmethod
    def _browser_headers(transport: Any) -> dict[str, str]:
        return {
            **transport.browser_headers(),
            "accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "upgrade-insecure-requests": "1",
            "sec-fetch-site": "none",
            "sec-fetch-mode": "navigate",
            "sec-fetch-dest": "document",
        }

    @staticmethod
    def _grpc_headers(transport: Any, referer: str) -> dict[str, str]:
        return {
            **transport.browser_headers(),
            "content-type": "application/grpc-web+proto",
            "x-grpc-web": "1",
            "x-user-agent": CONNECT_VERSION,
            "accept": "*/*",
            "origin": ACCOUNTS_ORIGIN,
            "referer": referer,
            "sec-fetch-site": "same-origin",
            "sec-fetch-mode": "cors",
            "sec-fetch-dest": "empty",
        }

    def _load_metadata(self, transport: Any) -> SignupMetadata:
        try:
            transport.request("GET", HOME_URL, headers=self._browser_headers(transport))
        except Exception:
            pass
        response = transport.request(
            "GET", SIGNUP_URL, headers=self._browser_headers(transport), allow_redirects=True
        )
        if response.status_code >= 400:
            raise GrokProtocolError(
                f"signup page returned HTTP {response.status_code}",
                stage="metadata",
                code="metadata_http_error",
                retryable=response.status_code in {403, 429} or response.status_code >= 500,
                diagnostics={"http_status": response.status_code},
            )

        def load_chunk(path: str) -> str:
            chunk = transport.request(
                "GET",
                f"{ACCOUNTS_ORIGIN}{path}",
                headers=transport.browser_headers(),
            )
            if chunk.status_code >= 400:
                return ""
            return chunk.text

        try:
            return parse_signup_metadata(
                response.text,
                signup_url=SIGNUP_URL,
                load_chunk=load_chunk,
                fetched_at=self.clock(),
            )
        except Exception as exc:
            raise GrokProtocolError(
                f"signup metadata parse failed: {exc}",
                stage="metadata",
                code="metadata_parse_failed",
                retryable=True,
            ) from exc

    def _grpc_call(
        self,
        transport: Any,
        url: str,
        fields: list[tuple[int, str]],
        referer: str,
    ) -> GrpcResult:
        message = grpc_web.encode_message(fields)
        framed = grpc_web.frame_request(message)
        response = transport.request(
            "POST",
            url,
            headers={**self._grpc_headers(transport, referer), "content-length": str(len(framed))},
            body=framed,
        )
        try:
            parsed = grpc_web.parse_response(response.body) if response.body else {
                "messages": [], "trailers": {}, "grpc_status": None
            }
        except ValueError as exc:
            raise GrokProtocolError(
                "invalid gRPC-Web response",
                stage="grpc",
                code="grpc_invalid_response",
                retryable=True,
                diagnostics={"http_status": response.status_code},
            ) from exc
        grpc_status = parsed["grpc_status"]
        return GrpcResult(
            ok=response.status_code == 200 and grpc_status == 0,
            http_status=response.status_code,
            grpc_status=grpc_status,
            messages=parsed["messages"],
            trailers=parsed["trailers"],
            raw=response.body,
        )

    def _send_otp(self, transport: Any, email: str, metadata: SignupMetadata) -> None:
        result = self._grpc_call(transport, CREATE_CODE_RPC, [(1, email)], metadata.signup_url)
        if not result.ok:
            raise GrokProtocolError(
                "xAI rejected email validation code request",
                stage="send_otp",
                code="otp_send_rejected",
                retryable=result.http_status >= 500 or result.http_status == 429,
                diagnostics={"http_status": result.http_status, "grpc_status": result.grpc_status},
            )

    def _verify_otp(
        self, transport: Any, email: str, code: str, metadata: SignupMetadata
    ) -> bool:
        return self._grpc_call(
            transport,
            VERIFY_CODE_RPC,
            [(1, email), (2, code)],
            metadata.signup_url,
        ).ok

    @staticmethod
    def _signup_error(body: str, status_code: int) -> str:
        lowered = str(body or "").lower()
        if "server action not found" in lowered or "failed to find server action" in lowered:
            return "metadata_action_not_found"
        if "already exists" in lowered or "account_exists" in lowered:
            return "account_already_exists"
        if "invalid-validation-code" in lowered or "validation-code-invalid" in lowered:
            return "otp_invalid"
        if "validation-code-expired" in lowered:
            return "otp_expired"
        if any(value in lowered for value in ("turnstile", "captcha", "anti_abuse")):
            return "turnstile_rejected"
        if status_code == 429 or "rate_limited" in lowered or "rate limit" in lowered:
            return "signup_rate_limited"
        return ""

    def _create_account(
        self,
        transport: Any,
        *,
        email: str,
        password: str,
        code: str,
        turnstile_token: str,
        given_name: str,
        family_name: str,
        metadata: SignupMetadata,
    ) -> SignupResponse:
        payload = [
            {
                "emailValidationCode": code,
                "createUserAndSessionRequest": {
                    "email": email,
                    "givenName": given_name,
                    "familyName": family_name,
                    "clearTextPassword": password,
                    "tosAcceptedVersion": 1,
                },
                "turnstileToken": turnstile_token,
                "conversionId": str(uuid.uuid4()),
                "castleRequestToken": "",
            },
            {"client": "$T", "meta": "$undefined", "mutationKey": "$undefined"},
        ]
        body = json.dumps(payload, separators=(",", ":")).encode()
        try:
            response = transport.request(
                "POST",
                metadata.signup_url,
                headers={
                    **transport.browser_headers(),
                    "accept": "text/x-component",
                    "content-type": "text/plain;charset=UTF-8",
                    "next-action": metadata.next_action,
                    "next-router-state-tree": metadata.router_state_tree,
                    "origin": ACCOUNTS_ORIGIN,
                    "referer": metadata.signup_url,
                    "sec-fetch-site": "same-origin",
                    "sec-fetch-mode": "cors",
                    "sec-fetch-dest": "empty",
                    "content-length": str(len(body)),
                },
                body=body,
            )
        except Exception as exc:
            raise GrokProtocolError(
                "create account response was not received",
                stage="create_account",
                code="signup_transport_uncertain",
                retryable=True,
            ) from exc
        error_code = self._signup_error(response.text, response.status_code)
        if error_code:
            raise GrokProtocolError(
                f"create account rejected: {error_code}",
                stage="create_account",
                code=error_code,
                retryable=error_code not in {"account_already_exists"},
                diagnostics={"http_status": response.status_code},
            )
        if response.status_code != 200:
            raise GrokProtocolError(
                f"create account returned HTTP {response.status_code}",
                stage="create_account",
                code="signup_transport_error",
                retryable=response.status_code >= 500,
                diagnostics={"http_status": response.status_code},
            )
        return SignupResponse(
            ok=True,
            http_status=response.status_code,
            rsc_body=response.text,
            set_cookies=response.set_cookies,
        )

    def _password_session(
        self,
        transport: Any,
        *,
        email: str,
        password: str,
        turnstile_token: str,
    ) -> None:
        try:
            transport.request(
                "GET", SIGNIN_URL, headers=self._browser_headers(transport), allow_redirects=True
            )
        except Exception:
            pass
        request_message = _encode_create_session_request(email.lower(), password, turnstile_token)
        framed = grpc_web.frame_request(request_message)
        response = transport.request(
            "POST",
            CREATE_SESSION_RPC,
            headers={**self._grpc_headers(transport, SIGNIN_URL), "content-length": str(len(framed))},
            body=framed,
        )
        for header in response.set_cookies:
            parsed = parse_cookie_header(header)
            if parsed and parsed[0] in {"sso", "sso-rw"}:
                transport.set_cookie(parsed[0], parsed[1], domain=".x.ai")
        if response.body:
            try:
                parsed_response = grpc_web.parse_response(response.body)
            except ValueError:
                parsed_response = {"messages": []}
            for message in parsed_response.get("messages") or []:
                token = _find_jwt(message)
                if token:
                    transport.set_cookie("sso", token, domain=".x.ai")
                    break

    @staticmethod
    def _emit(progress: Callable[[ProtocolEvent], None] | None, stage: str, message: str) -> None:
        if progress:
            progress(ProtocolEvent(stage=stage, message=message))

    def register(
        self,
        *,
        email: str,
        password: str,
        receive_otp: Callable[[], str],
        solve_turnstile: Callable[[str, str], str],
        progress: Callable[[ProtocolEvent], None] | None = None,
        cancel_check: Callable[[], None] = lambda: None,
    ) -> ProtocolRegistrationResult:
        email = str(email or "").strip().lower()
        password = str(password or "")
        if not email or "@" not in email:
            raise GrokProtocolError("email is required", stage="initializing", code="email_invalid")
        if not password:
            raise GrokProtocolError("password is required", stage="initializing", code="password_missing")

        transport = self.transport_factory()
        started = self.clock()
        timings: dict[str, int] = {}
        given_name = _random_name()
        family_name = _random_name()
        last_error: GrokProtocolError | None = None
        try:
            cancel_check()
            metadata_started = self.clock()
            metadata = self.metadata_cache.get(lambda: self._load_metadata(transport))
            timings["metadata"] = int((self.clock() - metadata_started) * 1000)

            for attempt in range(1, 3):
                cancel_check()
                self._emit(progress, "turnstile", "solving Turnstile")
                captcha_started = self.clock()
                token = str(solve_turnstile(metadata.signup_url, metadata.turnstile_sitekey) or "")
                timings[f"turnstile_{attempt}"] = int((self.clock() - captcha_started) * 1000)
                if not token:
                    raise GrokProtocolError(
                        "captcha solver returned an empty token",
                        stage="turnstile",
                        code="turnstile_empty",
                        retryable=True,
                    )

                self._send_otp(transport, email, metadata)
                raw_code = receive_otp()
                code = _normalize_otp(raw_code)
                if not self._verify_otp(transport, email, code, metadata):
                    raise GrokProtocolError(
                        "email verification code was rejected",
                        stage="verify_otp",
                        code="otp_invalid",
                    )

                create_kwargs = {
                    "email": email,
                    "password": password,
                    "code": code,
                    "turnstile_token": token,
                    "given_name": given_name,
                    "family_name": family_name,
                    "metadata": metadata,
                }
                try:
                    signup_response = self._create_account(transport, **create_kwargs)
                except GrokProtocolError as exc:
                    if exc.code == "metadata_action_not_found":
                        self.metadata_cache.invalidate(metadata.generation)
                        metadata = self.metadata_cache.get(lambda: self._load_metadata(transport))
                        create_kwargs["metadata"] = metadata
                        signup_response = self._create_account(transport, **create_kwargs)
                    elif exc.code in _RECOVERABLE_FULL_REFRESH and attempt == 1:
                        last_error = exc
                        continue
                    elif exc.code in _PASSWORD_FALLBACK_CODES:
                        signup_response = SignupResponse(ok=False, http_status=0)
                    else:
                        raise

                try:
                    credentials = self.sso_extractor.extract(
                        transport=transport, signup_response=signup_response
                    )
                except GrokProtocolError as exc:
                    if exc.code not in {"sso_missing", "sso_rw_missing"}:
                        raise
                    self._emit(progress, "password_session", "recovering session cookies")
                    signin_token = str(
                        solve_turnstile(SIGNIN_URL, metadata.turnstile_sitekey) or ""
                    )
                    if not signin_token:
                        raise GrokProtocolError(
                            "captcha solver returned an empty sign-in token",
                            stage="password_session",
                            code="turnstile_empty",
                            retryable=True,
                        )
                    self._password_session(
                        transport,
                        email=email,
                        password=password,
                        turnstile_token=signin_token,
                    )
                    credentials = self.sso_extractor.extract(
                        transport=transport, signup_response=signup_response
                    )

                timings["total"] = int((self.clock() - started) * 1000)
                return ProtocolRegistrationResult(
                    email=email,
                    password=password,
                    given_name=given_name,
                    family_name=family_name,
                    sso=credentials.sso,
                    sso_rw=credentials.sso_rw,
                    metadata={
                        "registration_mode": "protocol",
                        "protocol_engine": "xconsole",
                        "protocol_version": "1",
                        "sso_source": credentials.source,
                        "stage_timings_ms": timings,
                    },
                )

            if last_error:
                raise last_error
            raise GrokProtocolError(
                "registration attempts exhausted",
                stage="create_account",
                code="registration_attempts_exhausted",
                retryable=True,
            )
        finally:
            transport.close()
