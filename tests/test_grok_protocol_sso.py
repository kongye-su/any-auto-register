from __future__ import annotations

import base64
import json
import time

import pytest

from platforms.grok.protocol_signup.errors import GrokProtocolError
from platforms.grok.protocol_signup.models import SignupResponse
from platforms.grok.protocol_signup.sso import SsoExtractor


def jwt(exp: int) -> str:
    def enc(value):
        return base64.urlsafe_b64encode(
            json.dumps(value, separators=(",", ":")).encode()
        ).rstrip(b"=").decode()

    return f"{enc({'alg': 'none'})}.{enc({'exp': exp})}.signature"


class FakeTransport:
    def __init__(self, values=None, values_after_request=None):
        self.values = dict(values or {})
        self.values_after_request = dict(values_after_request or {})
        self.requests = []
        self.set_calls = []

    def cookies(self, names):
        return {name: self.values[name] for name in names if name in self.values}

    def set_cookie(self, name, value, *, domain):
        self.set_calls.append((name, value, domain))
        self.values[name] = value

    def request(self, method, url, **kwargs):
        self.requests.append((method, url, kwargs))
        self.values.update(self.values_after_request)
        return None

    @staticmethod
    def browser_headers():
        return {"user-agent": "test"}


def test_extract_uses_cookie_jar_fast_path_without_logging_secrets():
    read = jwt(int(time.time()) + 3600)
    write = jwt(int(time.time()) + 3600)
    transport = FakeTransport({"sso": read, "sso-rw": write})
    logs = []

    result = SsoExtractor(log_fn=logs.append).extract(
        transport=transport,
        signup_response=SignupResponse(ok=True, http_status=200),
    )

    assert result.sso == read
    assert result.sso_rw == write
    assert result.source == "cookie_jar"
    assert read not in "\n".join(logs)
    assert write not in "\n".join(logs)


def test_extract_reads_both_cookies_from_create_account_set_cookie():
    read = jwt(int(time.time()) + 3600)
    write = jwt(int(time.time()) + 3600)
    response = SignupResponse(
        ok=True,
        http_status=200,
        set_cookies=[
            f"sso={read}; Domain=.x.ai; Path=/",
            f"sso-rw={write}; Domain=.x.ai; Path=/",
        ],
    )

    result = SsoExtractor().extract(transport=FakeTransport(), signup_response=response)

    assert result.source == "create_set_cookie"
    assert result.sso == read
    assert result.sso_rw == write


def test_extract_follows_rsc_set_cookie_url_then_reads_cookie_jar():
    read = jwt(int(time.time()) + 3600)
    write = jwt(int(time.time()) + 3600)
    transport = FakeTransport(values_after_request={"sso": read, "sso-rw": write})
    response = SignupResponse(
        ok=True,
        http_status=200,
        rsc_body='1:"https://auth.x.ai/set-cookie?q=token\\u0026redirect=grok"',
    )

    result = SsoExtractor().extract(transport=transport, signup_response=response)

    assert result.source == "rsc_cookie_chain"
    assert transport.requests[0][1] == "https://auth.x.ai/set-cookie?q=token&redirect=grok"


def test_extract_rejects_missing_sso_rw():
    transport = FakeTransport({"sso": jwt(int(time.time()) + 3600)})

    with pytest.raises(GrokProtocolError) as exc_info:
        SsoExtractor(landing_urls=()).extract(
            transport=transport,
            signup_response=SignupResponse(ok=True, http_status=200),
        )

    assert exc_info.value.stage == "extract_sso"
    assert exc_info.value.code == "sso_rw_missing"


def test_extract_rejects_expired_jwt_cookie():
    transport = FakeTransport(
        {"sso": jwt(int(time.time()) - 30), "sso-rw": jwt(int(time.time()) + 3600)}
    )

    with pytest.raises(GrokProtocolError) as exc_info:
        SsoExtractor(landing_urls=()).extract(
            transport=transport,
            signup_response=SignupResponse(ok=True, http_status=200),
        )

    assert exc_info.value.code == "sso_expired"
