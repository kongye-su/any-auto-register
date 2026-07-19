from __future__ import annotations

from types import SimpleNamespace

from platforms.grok.protocol_signup.transport import (
    GrokProtocolTransport,
    cookie_values,
    split_set_cookie_header,
)


class FakeCookie:
    def __init__(self, name: str, value: str):
        self.name = name
        self.value = value


class FakeCookies:
    def __init__(self):
        self.jar = [FakeCookie("sso", "read-token"), FakeCookie("sso-rw", "write-token")]

    def __iter__(self):
        return iter(["sso", "sso-rw"])

    def items(self):
        return [("sso", "mapping-read"), ("other", "value")]

    def get_dict(self):
        return {"sso-rw": "mapping-write"}


class FakeSession:
    def __init__(self):
        self.cookies = FakeCookies()
        self.calls = []
        self.closed = False

    def request(self, **kwargs):
        self.calls.append(kwargs)
        return SimpleNamespace(
            status_code=200,
            headers={
                "Set-Cookie": (
                    "a=1; Path=/; HttpOnly, "
                    "b=2; Expires=Wed, 21 Oct 2026 07:28:00 GMT; Path=/"
                )
            },
            content=b"body",
            url="https://accounts.x.ai/final",
        )

    def close(self):
        self.closed = True


def test_cookie_values_reads_underlying_cookie_jar_before_mapping_views():
    values = cookie_values(FakeCookies(), {"sso", "sso-rw"})

    assert values == {"sso": "read-token", "sso-rw": "write-token"}


def test_split_set_cookie_header_preserves_expires_commas():
    header = (
        "a=1; Path=/; HttpOnly, "
        "b=2; Expires=Wed, 21 Oct 2026 07:28:00 GMT; Path=/"
    )

    assert split_set_cookie_header(header) == [
        "a=1; Path=/; HttpOnly",
        "b=2; Expires=Wed, 21 Oct 2026 07:28:00 GMT; Path=/",
    ]


def test_transport_request_applies_timeout_proxy_and_returns_response_shape():
    session = FakeSession()
    transport = GrokProtocolTransport(
        proxy="http://127.0.0.1:7890",
        timeout=12,
        session=session,
    )

    response = transport.request(
        "POST",
        "https://accounts.x.ai/rpc",
        headers={"x-test": "1"},
        body=b"request",
    )

    assert session.calls == [
        {
            "method": "POST",
            "url": "https://accounts.x.ai/rpc",
            "headers": {"x-test": "1"},
            "data": b"request",
            "timeout": 12.0,
            "allow_redirects": False,
            "proxies": {
                "http": "http://127.0.0.1:7890",
                "https": "http://127.0.0.1:7890",
            },
        }
    ]
    assert response.status_code == 200
    assert response.body == b"body"
    assert response.url == "https://accounts.x.ai/final"
    assert response.set_cookies == [
        "a=1; Path=/; HttpOnly",
        "b=2; Expires=Wed, 21 Oct 2026 07:28:00 GMT; Path=/",
    ]


def test_transport_close_closes_underlying_session():
    session = FakeSession()
    transport = GrokProtocolTransport(session=session)

    transport.close()

    assert session.closed is True
