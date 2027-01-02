from __future__ import annotations

import json
from dataclasses import asdict, fields
import pytest

from app.platforms.platform_env import PlatformEnv
from platforms.operations import CheckResult


class FakeResponse:
    """Complete response double for every attribute the status client consumes."""

    def __init__(self, status_code: int, content: bytes):
        self.status_code = status_code
        self.content = content
        self.closed = False
        self.headers = {"content-type": "application/json"}
        self.url = "https://grok.com/rest/rate-limits"
        self.reason = "fake response"

    @classmethod
    def from_json(cls, payload: object, *, status_code: int = 200) -> "FakeResponse":
        return cls(status_code, json.dumps(payload).encode("utf-8"))

    def json(self):
        return json.loads(self.content)

    def close(self):
        self.closed = True


class FakeSession:
    def __init__(self, responses=()):
        self.responses = list(responses)
        self.calls: list[dict] = []
        self.proxies: dict[str, str] = {}
        self.headers: dict[str, str] = {}

    def _request(self, url: str, **kwargs):
        self.calls.append({"url": url, **kwargs})
        if not self.responses:
            raise AssertionError("unexpected HTTP request")
        response = self.responses.pop(0)
        if isinstance(response, BaseException):
            raise response
        return response

    def post(self, url: str, **kwargs):
        return self._request(url, **kwargs)

    def get(self, url: str, **kwargs):
        return self._request(url, **kwargs)


def _account_status_module():
    from platforms.grok import account_status

    return account_status


def _errors_module():
    from platforms.grok import errors

    return errors


def _quota(total: object, *, remaining: int = 6, window: int = 7_200) -> dict:
    return {
        "totalQueries": total,
        "remainingQueries": remaining,
        "windowSizeSeconds": window,
    }


@pytest.mark.parametrize(
    ("mode", "total", "expected"),
    [
        ("auto", 7, "basic"),
        ("auto", 20, "basic"),
        ("auto", 50, "super"),
        ("auto", 150, "heavy"),
        ("fast", 30, "basic"),
        ("fast", 140, "super"),
        ("fast", 400, "heavy"),
    ],
)
def test_infer_web_plan_maps_all_recognized_totals(mode, total, expected):
    subject = _account_status_module()

    assert subject.infer_web_plan([subject.ModeSignal(mode, total)]) == expected


def test_infer_web_plan_chooses_lower_tier_for_conflicting_recognized_signals():
    subject = _account_status_module()

    signals = [subject.ModeSignal("auto", 150), subject.ModeSignal("fast", 30)]

    assert subject.infer_web_plan(signals) == "basic"


@pytest.mark.parametrize(
    "signals",
    [
        [("auto", 21)],
        [("fast", 31)],
        [("auto", 21), ("fast", 31)],
        [("future-mode", 20)],
        [],
    ],
)
def test_infer_web_plan_returns_unknown_for_unrecognized_positive_signals(signals):
    subject = _account_status_module()

    typed_signals = [subject.ModeSignal(mode, total) for mode, total in signals]

    assert subject.infer_web_plan(typed_signals) == "unknown"


def test_public_result_types_contain_only_the_stable_non_quota_contract():
    subject = _account_status_module()

    assert [(field.name, field.type) for field in fields(subject.ModeSignal)] == [
        ("mode", "str"),
        ("total", "int"),
    ]
    assert [field.name for field in fields(subject.WebCheck)] == [
        "status",
        "plan",
        "error_code",
    ]
    assert subject.WebCheck("valid") == subject.WebCheck(
        status="valid", plan="unknown", error_code=""
    )


def test_error_types_expose_only_stable_codes_and_expected_hierarchy():
    errors = _errors_module()

    credential = errors.CredentialRejected("unauthorized")
    temporary = errors.TemporaryUpstreamError("http_429")
    egress = errors.EgressRejected("forbidden")
    parse = errors.ResponseParseError("malformed_json")

    assert credential.code == str(credential) == "unauthorized"
    assert temporary.code == str(temporary) == "http_429"
    assert egress.code == str(egress) == "forbidden"
    assert parse.code == str(parse) == "malformed_json"
    assert isinstance(egress, errors.TemporaryUpstreamError)
    assert isinstance(parse, errors.TemporaryUpstreamError)
    assert not hasattr(parse, "body")


def test_check_posts_both_modes_and_returns_inferred_plan_without_quota_values():
    subject = _account_status_module()
    session = FakeSession(
        [
            FakeResponse.from_json(_quota(20, remaining=123_456, window=654_321)),
            FakeResponse.from_json(_quota(140, remaining=234_567, window=765_432)),
        ]
    )
    client = subject.GrokWebStatusClient(session=session)

    result = client.check("sso-token")

    assert result == subject.WebCheck(status="valid", plan="basic", error_code="")
    assert asdict(result) == {"status": "valid", "plan": "basic", "error_code": ""}
    serialized = repr(result)
    for quota_value in (123_456, 654_321, 234_567, 765_432):
        assert str(quota_value) not in serialized
    assert [call["json"] for call in session.calls] == [
        {"modelName": "auto"},
        {"modelName": "fast"},
    ]


@pytest.mark.parametrize(
    "other_mode_response",
    [
        FakeResponse.from_json({"message": "sensitive unauthorized body"}, status_code=401),
        FakeResponse.from_json({"message": "sensitive forbidden body"}, status_code=403),
        FakeResponse.from_json({"message": "sensitive throttled body"}, status_code=429),
        FakeResponse.from_json({"message": "sensitive server body"}, status_code=500),
        TimeoutError("sensitive timeout detail"),
        FakeResponse(200, b"not-json-sensitive"),
        FakeResponse.from_json([{"totalQueries": 30}]),
        FakeResponse.from_json(_quota(True)),
        FakeResponse.from_json(_quota(0)),
        FakeResponse.from_json({"remainingQueries": 1, "windowSizeSeconds": 2}),
    ],
    ids=[
        "unauthorized",
        "forbidden",
        "throttled",
        "server-error",
        "timeout",
        "malformed-json",
        "nonobject-json",
        "boolean-total",
        "zero-total",
        "missing-total",
    ],
)
def test_one_success_overrides_every_other_mode_error(other_mode_response):
    subject = _account_status_module()
    session = FakeSession(
        [FakeResponse.from_json(_quota(20)), other_mode_response]
    )

    result = subject.GrokWebStatusClient(session=session).check("sso-token")

    assert result == subject.WebCheck(status="valid", plan="basic", error_code="")
    assert "sensitive" not in repr(result)


def test_one_success_overrides_an_oversize_other_mode_response():
    subject = _account_status_module()
    oversize = FakeResponse(200, b"x" * (subject.MAX_RESPONSE_BYTES + 1))
    session = FakeSession([FakeResponse.from_json(_quota(20)), oversize])

    result = subject.GrokWebStatusClient(session=session).check("sso-token")

    assert result == subject.WebCheck(status="valid", plan="basic", error_code="")


def test_later_fast_success_overrides_an_earlier_error():
    subject = _account_status_module()
    session = FakeSession(
        [
            FakeResponse.from_json({"message": "forbidden"}, status_code=403),
            FakeResponse.from_json(_quota(30)),
        ]
    )

    result = subject.GrokWebStatusClient(session=session).check("sso-token")

    assert result == subject.WebCheck(status="valid", plan="basic", error_code="")


def test_unknown_positive_totals_are_valid_with_unknown_plan():
    subject = _account_status_module()
    session = FakeSession(
        [FakeResponse.from_json(_quota(21)), FakeResponse.from_json(_quota(31))]
    )

    result = subject.GrokWebStatusClient(session=session).check("sso-token")

    assert result == subject.WebCheck(status="valid", plan="unknown", error_code="")


@pytest.mark.parametrize("token", [None, "", "   ", "\t"])
def test_missing_sso_returns_invalid_without_request(token):
    subject = _account_status_module()
    session = FakeSession()

    result = subject.GrokWebStatusClient(session=session).check(token)

    assert result == subject.WebCheck(
        status="invalid", plan="unknown", error_code="missing_sso"
    )
    assert session.calls == []


@pytest.mark.parametrize(
    "token",
    [
        "token\rvalue",
        "token\nvalue",
        "token\x00value",
        "\rtoken",
        "token\n",
    ],
)
def test_control_characters_in_sso_are_rejected_without_request_or_echo(token):
    subject = _account_status_module()
    session = FakeSession()

    result = subject.GrokWebStatusClient(session=session).check(token)

    assert result == subject.WebCheck(
        status="invalid", plan="unknown", error_code="invalid_sso"
    )
    assert session.calls == []
    assert token not in repr(result)


@pytest.mark.parametrize(
    "token",
    [
        "abc; injected=1",
        "token\x01value",
        "token\x7fvalue",
        "token value",
        'token"value',
        "token,value",
        "token\\value",
        "token\N{LATIN SMALL LETTER E WITH ACUTE}value",
    ],
)
def test_rfc6265_unsafe_cookie_octets_are_rejected_without_request(token):
    subject = _account_status_module()
    session = FakeSession()

    result = subject.GrokWebStatusClient(session=session).check(token)

    assert result == subject.WebCheck(
        status="invalid", plan="unknown", error_code="invalid_sso"
    )
    assert session.calls == []
    assert token not in repr(result)


def test_two_unauthorized_responses_reject_the_credential():
    subject = _account_status_module()
    session = FakeSession(
        [
            FakeResponse.from_json({"secret": "first"}, status_code=401),
            FakeResponse.from_json({"secret": "second"}, status_code=401),
        ]
    )

    result = subject.GrokWebStatusClient(session=session).check("sso-token")

    assert result == subject.WebCheck(
        status="invalid", plan="unknown", error_code="credential_rejected"
    )


def test_any_unauthorized_response_wins_when_neither_mode_succeeds():
    subject = _account_status_module()
    session = FakeSession(
        [
            FakeResponse(200, b"malformed"),
            FakeResponse.from_json({"secret": "unauthorized"}, status_code=401),
        ]
    )

    result = subject.GrokWebStatusClient(session=session).check("sso-token")

    assert result.error_code == "credential_rejected"
    assert result.status == "invalid"


def test_forbidden_has_precedence_over_other_temporary_errors():
    subject = _account_status_module()
    session = FakeSession(
        [
            FakeResponse.from_json({"secret": "throttled"}, status_code=429),
            FakeResponse.from_json({"secret": "forbidden"}, status_code=403),
        ]
    )

    result = subject.GrokWebStatusClient(session=session).check("sso-token")

    assert result == subject.WebCheck(
        status="unknown", plan="unknown", error_code="forbidden"
    )


@pytest.mark.parametrize(
    ("responses", "expected_code"),
    [
        (
            [
                FakeResponse.from_json({"secret": "throttled"}, status_code=429),
                FakeResponse.from_json({"secret": "server"}, status_code=500),
            ],
            "http_429",
        ),
        (
            [
                FakeResponse.from_json({"secret": "teapot"}, status_code=418),
                FakeResponse.from_json({"secret": "server"}, status_code=503),
            ],
            "http_418",
        ),
        ([TimeoutError("secret"), ConnectionError("secret")], "network_error"),
        ([FakeResponse(200, b"not json"), FakeResponse(200, b"also not json")], "malformed_json"),
        (
            [FakeResponse.from_json([1, 2]), FakeResponse.from_json("object required")],
            "nonobject_json",
        ),
        (
            [FakeResponse.from_json(_quota(True)), FakeResponse.from_json(_quota(False))],
            "invalid_total_queries",
        ),
        (
            [FakeResponse.from_json(_quota(0)), FakeResponse.from_json(_quota(-1))],
            "invalid_total_queries",
        ),
        (
            [FakeResponse.from_json({}), FakeResponse.from_json({"totalQueries": None})],
            "invalid_total_queries",
        ),
    ],
    ids=[
        "429-first",
        "other-http-first",
        "network",
        "malformed-json",
        "nonobject-json",
        "boolean-total",
        "nonpositive-total",
        "missing-total",
    ],
)
def test_no_success_returns_first_stable_temporary_or_parse_code(responses, expected_code):
    subject = _account_status_module()
    session = FakeSession(responses)

    result = subject.GrokWebStatusClient(session=session).check("sso-token")

    assert result == subject.WebCheck(
        status="unknown", plan="unknown", error_code=expected_code
    )
    assert "secret" not in repr(result)


def test_oversize_response_returns_stable_parse_error():
    subject = _account_status_module()
    oversize = FakeResponse(200, b"x" * (subject.MAX_RESPONSE_BYTES + 1))
    session = FakeSession([oversize, oversize])

    result = subject.GrokWebStatusClient(session=session).check("sso-token")

    assert result == subject.WebCheck(
        status="unknown", plan="unknown", error_code="response_too_large"
    )


def test_oversize_stream_stops_after_limit_probe_and_closes_response():
    subject = _account_status_module()

    class StreamingResponse:
        status_code = 200

        def __init__(self):
            self.bytes_read = 0
            self.closed = False

        def iter_content(self):
            for chunk in (
                b"x" * subject.MAX_RESPONSE_BYTES,
                b"!",
                b"sensitive unread tail",
            ):
                self.bytes_read += len(chunk)
                yield chunk

        def close(self):
            self.closed = True

    oversize = StreamingResponse()
    session = FakeSession([oversize, FakeResponse.from_json(_quota(30))])

    result = subject.GrokWebStatusClient(session=session).check("sso-token")

    assert result == subject.WebCheck(status="valid", plan="basic", error_code="")
    assert session.calls[0]["stream"] is True
    assert oversize.bytes_read == subject.MAX_RESPONSE_BYTES + 1
    assert oversize.closed is True


def test_request_uses_browser_headers_stripped_cookie_proxy_and_timeout():
    subject = _account_status_module()
    session = FakeSession(
        [FakeResponse.from_json(_quota(20)), FakeResponse.from_json(_quota(30))]
    )
    client = subject.GrokWebStatusClient(
        session=session,
        proxy="http://127.0.0.1:8080",
        timeout=12.5,
    )

    result = client.check("  sso-token  ")

    assert result.status == "valid"
    assert session.proxies == {
        "http": "http://127.0.0.1:8080",
        "https": "http://127.0.0.1:8080",
    }
    assert len(session.calls) == 2
    for call in session.calls:
        assert call["url"] == "https://grok.com/rest/rate-limits"
        assert call["timeout"] == 12.5
        headers = call["headers"]
        assert headers["Content-Type"] == "application/json"
        assert headers["Origin"] == "https://grok.com"
        assert headers["Referer"] == "https://grok.com/"
        assert headers["Accept"] == "*/*"
        assert headers["Accept-Language"]
        assert "Chrome/131" in headers["User-Agent"]
        assert headers["Cookie"] == "sso=sso-token"


@pytest.mark.parametrize(
    ("requested", "expected"),
    [
        (999, 30.0),
        (0, 1.0),
        (-5, 1.0),
    ],
)
def test_request_timeout_is_bounded(requested, expected):
    subject = _account_status_module()
    session = FakeSession(
        [FakeResponse.from_json(_quota(20)), FakeResponse.from_json(_quota(30))]
    )

    subject.GrokWebStatusClient(session=session, timeout=requested).check("token")

    assert {call["timeout"] for call in session.calls} == {expected}


def test_default_client_creates_chrome131_session_and_applies_proxy(monkeypatch):
    subject = _account_status_module()
    created: dict = {}
    session = FakeSession()

    def session_factory(**kwargs):
        created.update(kwargs)
        return session

    monkeypatch.setattr(subject.cffi_requests, "Session", session_factory)

    client = subject.GrokWebStatusClient(proxy="socks5://127.0.0.1:1080")

    assert client.session is session
    assert created == {"impersonate": "chrome131"}
    assert session.proxies == {
        "http": "socks5://127.0.0.1:1080",
        "https": "socks5://127.0.0.1:1080",
    }


def _install_plugin_status_client(monkeypatch, web_check):
    from platforms.grok import plugin

    checked_sso: list[str] = []

    class FakeGrokWebStatusClient:
        def __init__(self, *args, **kwargs):
            pass

        def check(self, sso):
            checked_sso.append(sso)
            return web_check

    monkeypatch.setattr(
        plugin, "GrokWebStatusClient", FakeGrokWebStatusClient, raising=False
    )
    return checked_sso


@pytest.mark.parametrize(
    ("web_status", "web_plan", "error_code", "expected_valid", "lifecycle", "plan"),
    [
        ("valid", "basic", "", True, "trial", "basic"),
        ("valid", "super", "", True, "subscribed", "super"),
        ("valid", "heavy", "", True, "subscribed", "heavy"),
        ("valid", "unknown", "", True, "registered", "unknown"),
        ("invalid", "unknown", "credential_rejected", False, None, None),
    ],
    ids=["basic", "super", "heavy", "valid-unknown", "invalid"],
)
def test_grok_plugin_check_valid_maps_web_check(
    monkeypatch,
    web_status,
    web_plan,
    error_code,
    expected_valid,
    lifecycle,
    plan,
):
    from core.schemas import Account
    from platforms.grok import plugin

    subject = _account_status_module()
    web_check = subject.WebCheck(web_status, web_plan, error_code)
    checked_sso = _install_plugin_status_client(monkeypatch, web_check)
    account = Account(
        platform="grok",
        email="person@example.com",
        password="password",
        extra={"sso": "account-extra-sso", "remainingQueries": 999_999},
    )

    platform = plugin.GrokPlatform()
    with PlatformEnv() as env:
        result = platform.check_valid(account, env)
    valid, overview = result.valid, result.overview

    assert isinstance(result, CheckResult)
    assert vars(platform) == {}
    assert valid is expected_valid
    assert checked_sso == ["account-extra-sso"]
    assert overview["check_source"] == "grok_web"
    assert overview["check_error_code"] == error_code
    if expected_valid:
        assert overview["plan"] == plan
        expected_subscription_status = {"basic": "trial", "super": "subscribed", "heavy": "subscribed"}.get(web_plan)
        if expected_subscription_status:
            assert overview["subscription_status"] == expected_subscription_status
        else:
            assert "subscription_status" not in overview
    else:
        assert "plan" not in overview
        assert "subscription_status" not in overview


@pytest.mark.parametrize("proxy", [None, "http://127.0.0.1:8080"])
def test_grok_plugin_check_valid_reads_sso_from_account_extra(monkeypatch, proxy):
    from core.schemas import Account
    from platforms.grok import plugin
    from unittest.mock import Mock

    subject = _account_status_module()
    web_check = subject.WebCheck("valid", "basic", "")
    client = Mock()
    client.return_value.check.return_value = web_check
    monkeypatch.setattr(plugin, "GrokWebStatusClient", client)
    account = Account(
        platform="grok",
        email="person@example.com",
        password="password",
        token="not-the-sso",
        extra={"sso": "sso-from-extra"},
    )

    platform = plugin.GrokPlatform()
    with PlatformEnv(proxy=proxy) as env:
        result = platform.check_valid(account, env)

    assert result == CheckResult(valid=True, overview={
        "plan": "basic",
        "subscription_status": "trial",
        "check_source": "grok_web",
        "check_error_code": "",
    })
    client.assert_called_once_with(**({"proxy": proxy} if proxy else {}))
    client.return_value.check.assert_called_once_with("sso-from-extra")
    assert vars(platform) == {}


def test_grok_plugin_check_valid_raises_on_unknown(monkeypatch):
    from core.schemas import Account
    from platforms.grok import plugin
    from platforms.grok.errors import TemporaryUpstreamError

    subject = _account_status_module()
    web_check = subject.WebCheck("unknown", "unknown", "http_429")
    _install_plugin_status_client(monkeypatch, web_check)
    account = Account(
        platform="grok",
        email="person@example.com",
        password="password",
        extra={"sso": "sso-from-extra"},
    )
    platform = plugin.GrokPlatform()

    with PlatformEnv() as env, pytest.raises(TemporaryUpstreamError) as exc:
        platform.check_valid(account, env)
    assert str(exc.value) == "http_429"
    assert vars(platform) == {}


def test_grok_plugin_allows_every_structured_web_plan():
    from platforms.grok.plugin import GrokPlatform

    assert GrokPlatform.allowed_plans == ("unknown", "basic", "super", "heavy")


def test_grok_plugin_supports_protocol_for_account_checks():
    from platforms.grok.plugin import GrokPlatform

    platform = GrokPlatform()

    assert platform.resolve_executor_type("default") == "protocol"
    assert "protocol" in platform.supported_executors
    assert vars(platform) == {}


def test_grok_oauth_worker_uses_platform_env(monkeypatch):
    from unittest.mock import Mock

    from platforms.grok.plugin import GrokPlatform

    worker = Mock()
    monkeypatch.setattr("platforms.grok.protocol_mailbox.GrokProtocolOauthWorker", worker)

    with PlatformEnv(proxy="http://127.0.0.1:8080", log_fn=Mock()) as env:
        assert GrokPlatform.create_oauth_worker(env) is worker.return_value
        worker.assert_called_once_with(
            log_fn=env.log_fn,
            proxy=env.proxy,
            config_getter=env.get_config,
            config_setter=env.set_config,
        )

