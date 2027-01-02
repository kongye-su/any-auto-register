"""Pre-refactor registration snapshots. Run standalone with --noconftest for no SQLite file."""
from copy import deepcopy
from importlib import import_module
from importlib.util import find_spec
import builtins
import io
import os
import random
import socket
import sqlite3
import subprocess
import sys
import time
from types import ModuleType, SimpleNamespace
from unittest.mock import ANY, Mock, call, sentinel

import pytest

from core.schemas import Account, AccountStatus


EMAIL = "baseline-user@example.invalid"
RESULT_EMAIL = "registered@example.invalid"
PASSWORD = "fake" + "-registration-value"
PROXY = "http://proxy.example.invalid:8080"
PROFILE = "baseline-unused-profile"
CDP_URL = "http://cdp.example.invalid:9222"
EXTERNAL_ID = "mailbox-id"
MAIL_TOKEN = "fake" + "-mailbox-value"
OTP = "123456"
GROK_OTP = "ABC-123"
PHONE_NUMBER = "+12025550134"
LINK = "https://example.invalid/verify?magic_token=" + "a" * 64
MAIL_PROVIDER = "fixture-mail"
MAIL_CONTEXT = {
    "mailbox_provider_key": MAIL_PROVIDER,
    "auth": {"token": MAIL_TOKEN},
    "metadata": {"domain": "example.invalid"},
}
MAIL_SNAPSHOT = {
    "provider": MAIL_PROVIDER, "email": EMAIL, "external_id": EXTERNAL_ID, "extra": MAIL_CONTEXT,
}
BLINK_OVERVIEW = dict(
    remote_email=EMAIL, workspace_id="workspace-id", workspace_slug="workspace-slug", workspace_name="",
    customer_id="customer-id", plan="trial", plan_name="trial", plan_state="trial", membership_type="trial",
    plan_type="", is_personal=False, member_count=0, cancel_at_period_end=False, cancel_at="", referral_code="",
    daily_credits_used=0, daily_credits_limit=0, monthly_credits_used=0, monthly_credits_limit=0,
    billing_period_credits_used=0, billing_period_credits_limit=0, billing_period_start=0, billing_period_end=0,
    enable_usage_based_pricing=False, geo_country_code="", geo_country_name="", geo_city="", chips=["TRIAL"],
    cashier_url="checkout", checkout_session_id="checkout-id",
)
CONFIG_MAP = {"fixture-setting": "fixture-value"}
CAPTCHA_KEY = "fixture-captcha"
EXECUTORS = ("protocol", "headless", "headed")

# Executor order also appears in the unsupported-executor error.
PLATFORMS = {
    "anything": ("Anything", ["protocol"], ()),
    "blink": ("Blink.new", ["protocol"], ()),
    "cerebras": ("Cerebras", ["protocol"], ()),
    "chatgpt": ("ChatGPT", list(EXECUTORS), EXECUTORS),
    "cursor": ("Cursor", list(EXECUTORS), ()),
    "github": ("GitHub", ["headed", "headless"], ()),
    "grok": ("Grok", list(EXECUTORS), ("protocol", "headed")),
    "kiro": ("Kiro", list(EXECUTORS), ()),
    "openblocklabs": ("OpenBlockLabs", list(EXECUTORS), ("protocol", "headed")),
    "tavily": ("Tavily", list(EXECUTORS), ("headed",)),
    "trae": ("Trae.ai", list(EXECUTORS), ("protocol", "headed")),
    "windsurf": ("Windsurf", list(EXECUTORS), ()),
}

# Each pair is an exact Account field override and the complete platform-specific extra.
ACCOUNT_SNAPSHOTS = {
    "anything": (
        dict(password="", user_id="user-id", token="refresh", status=AccountStatus.SUBSCRIBED),
        dict(access_token="access", refresh_token="refresh", user_id="user-id", email=RESULT_EMAIL,
             organization_id="org-id", project_group_id="project-id", cashier_url="checkout",
             usage={"credits": 3}, account_overview={"plan_state": "subscribed"}, signup_payload={"ok": True}),
    ),
    "blink": (
        dict(email=EMAIL, password="", user_id="user-id", token="firebase-refresh", status=AccountStatus.TRIAL),
        dict(access_token="access", refresh_token="refresh", id_token="id-token", firebase_refresh_token="firebase-refresh",
             session_token="session", workspace_slug="workspace-slug", workspace_id="workspace-id", customer_id="customer-id",
             referral_code="referral", cashier_url="checkout", account_overview=BLINK_OVERVIEW),
    ),
    "cerebras": (
        dict(email=EMAIL, password="", user_id="user-id"),
        dict(api_key="api-key", session_token="session", session_jwt="session-jwt"),
    ),
    "chatgpt": (
        dict(user_id="account-id", token="access"),
        dict(access_token="access", refresh_token="refresh", id_token="id-token", session_token="session",
             workspace_id="workspace-id", cookies="session=cookie", profile={"name": "Baseline User"}),
    ),
    "cursor": (dict(token="cursor-token"), {}),
    "github": (
        dict(user_id="baseline-user"),
        dict(username="baseline-user", session_cookie="session", cookies='[{"name": "user_session", "value": "session"}]',
             cookie_names=["user_session"], browser_backend="chromium", account_overview={"plan_name": "free"}),
    ),
    "grok": (dict(), dict(sso="sso-cookie", sso_rw="rw-cookie", given_name="", family_name="")),
    "kiro": (
        dict(token="access"),
        dict(name="Kiro User", accessToken="access", sessionToken="session", csrfToken="", oauthProvider="",
             clientId="client-id", clientSecret="client-secret", refreshToken="refresh"),
    ),
    "openblocklabs": (dict(token="wos-token"), dict(wos_session="wos-token")),
    "tavily": (dict(), dict(api_key="api-key")),
    "trae": (
        dict(user_id="user-id", token="trae-token", region="fixture-region"),
        dict(cashier_url="checkout", ai_pay_host="pay-host", final_url=""),
    ),
    "windsurf": (
        dict(user_id="user-id", token="session", status=AccountStatus.EXPIRED),
        dict(name="Baseline User", auth_token="auth", session_token="session", account_id="account-id", org_id="org-id",
             account_overview={"plan_state": "expired"}, state_summary={"state": "fixture", "account_overview": {"plan_state": "expired"}}),
    ),
}
CHATGPT_PROTOCOL_EXTRA = dict(access_token="access", refresh_token="refresh", id_token="id-token",
                              session_token="session", workspace_id="workspace-id")
GROK_PROTOCOL_EXTRA = dict(
    sso="sso-cookie", sso_rw="rw-cookie", given_name="Baseline", family_name="User",
    registration_mode="protocol", protocol_engine="fixture-engine", protocol_version="fixture-version",
    sso_source="fixture-source", stage_timings_ms={"signup": 7},
)

BROWSER_WORKERS = {
    "chatgpt": "ChatGPTBrowserRegister",
    "cursor": "CursorBrowserRegister",
    "github": "GithubBrowserRegister",
    "grok": "GrokBrowserRegister",
    "kiro": "KiroBrowserRegister",
    "openblocklabs": "OpenBlockLabsBrowserRegister",
    "tavily": "TavilyBrowserRegister",
    "trae": "TraeBrowserRegister",
    "windsurf": "WindsurfBrowserRegister",
}
BROWSER_OTP_ARGS = {
    "chatgpt": dict(timeout=600),
    "github": dict(keyword="GitHub", timeout=180, code_pattern=r"\b(\d{6,8})\b"),
    "grok": dict(code_pattern=r"[A-Z0-9]{3}-[A-Z0-9]{3}"),
    "windsurf": dict(keyword="Windsurf", timeout=120, code_pattern=r"\b(\d{6})\b"),
}
PROTOCOL_OTP_ARGS = {
    "chatgpt": dict(timeout=120, code_pattern=r"(?<!\d)(\d{6})(?!\d)"),
    "grok": dict(code_pattern=r"[A-Z0-9]{3}-[A-Z0-9]{3}"),
    "kiro": dict(timeout=120),
    "windsurf": dict(keyword="Windsurf", timeout=120, code_pattern=r"\b(\d{6})\b"),
}
PROTOCOL_LINK_KEYWORDS = {"anything": "anything", "blink": "magic_token"}
MANAGED_EXECUTOR = {"cerebras", "tavily", "trae"}
PROTOCOL_CAPTCHA = {"cursor", "grok", "tavily"}
BROWSER_CAPTCHA = {"cursor", "tavily"}
BROWSER_PHONE_CALLBACK = {"chatgpt", "cursor"}


# These cases exercise the real protocol glue down to the clients that survive inlining.
# Each step contains its exact expected call and a synthetic reply.
PROTOCOL_CLIENTS = {
    "blink": ("core.BlinkRegister", [
        (call.step1_send_magic_link(EMAIL), True),
        (call.step2_redeem_magic_link("a" * 64, EMAIL),
         {"customToken": "custom-token", "user": {"id": "user-id"}, "workspaceSlug": "workspace-slug"}),
        (call.step3_firebase_signin("custom-token"), {"idToken": "id-token", "refreshToken": "firebase-refresh"}),
        (call.step4_exchange_app_token("id-token", workspace_slug="workspace-slug"),
         {"access_token": "access", "refresh_token": "refresh"}),
        (call.step5_get_session_token("id-token", workspace_slug="workspace-slug"), "session"),
        (call.step6_create_user("id-token", EMAIL, user_id="user-id", workspace_slug="workspace-slug"),
         {"active_workspace_id": "workspace-id"}),
        (call.step7_post_register("id-token", user_id="user-id", workspace_id="workspace-id", workspace_slug="workspace-slug"),
         {"referral_code": "referral"}),
        (call.fetch_session_data("id-token", session_token="session", workspace_slug="workspace-slug"),
         {"user": {"customer_id": "customer-id"}, "workspace": {"tier": "trial", "id": "workspace-id", "slug": "workspace-slug"}}),
        (call.create_checkout("id-token", price_id="price_1S2oW1IChkSeVZoQl1420r64", plan_id="pro",
                              workspace_id="workspace-id", workspace_slug="workspace-slug", session_token="session",
                              cancel_url="https://blink.new/workspace-slug?showPricing=true"),
         {"url": "checkout", "sessionId": "checkout-id"}),
    ]),
    "cerebras": ("core.CerebrasRegister", [
        (call.step1_send_otp(EMAIL), "method-id"),
        (call.step2_verify_otp(EMAIL, OTP, "method-id"),
         {"user_id": "user-id", "session_token": "session", "session_jwt": "session-jwt"}),
        (call.step3_get_or_create_api_key(), "api-key"),
    ]),
    "cursor": ("core.CursorRegister", [
        (call.step1_get_session(), ("state", "unused")),
        (call.step2_submit_email(EMAIL, "state"), None),
        (call.step3_submit_password(PASSWORD, EMAIL, "state", ANY), None),
        (call.step4_submit_otp(OTP, EMAIL, "state"), "auth-code"),
        (call.step5_get_token("auth-code", "state"), "cursor-token"),
    ]),
    "kiro": ("core.KiroRegister", [
        (call.step1_kiro_init(), "redirect"),
        (call.step2_get_wsh("redirect"), True),
        (call.step3_signin_flow(EMAIL), True),
        (call.step4_signup_flow(EMAIL), True),
        (call.step5_get_tes_token(), "tes-token"),
        (call.step6_profile_load(), True),
        (call.step7_send_otp(EMAIL), True),
        (call.step8_create_identity(OTP, EMAIL, "Kiro User"), {"registrationCode": "reg-code", "signInState": "sign-in"}),
        (call.step9_signup_registration("reg-code", "sign-in"), "signup"),
        (call.step10_set_password(PASSWORD, EMAIL, "signup"), "password-state"),
        (call.step11_final_login(EMAIL, "password-state"), True),
        (call.step12_get_tokens(), {"accessToken": "access", "sessionToken": "session"}),
        (call.step12f_device_auth("session"), {"clientId": "client-id", "clientSecret": "client-secret", "refreshToken": "refresh"}),
    ]),
    "openblocklabs": ("core.OpenBlockLabsRegister", [
        (call.step1_initiate_signup(), True),
        (call.step2_get_signup_page(), True),
        (call.step3_submit_signup(EMAIL, "Vtkgn", "Kuhmp"), True),
        (call.step4_get_password_page(), True),
        (call.step5_submit_password(EMAIL, PASSWORD, "Vtkgn", "Kuhmp"), "pending-token"),
        (call.step6_get_email_verification_page(), True),
        (call.step7_submit_otp(EMAIL, OTP, "pending-token"), "auth-code"),
        (call.step8_exchange_callback("auth-code"), "wos-token"),
        (call.step9_create_personal_org(), None),
    ]),
    "tavily": ("core.TavilyRegister", [
        (call.step1_authorize(), "state"),
        (call.step2_solve_captcha(), "captcha-token"),
        (call.step3_submit_email(EMAIL, "state", "captcha-token"), "challenge-state"),
        (call.step4_submit_otp(OTP, "challenge-state"), "password-state"),
        (call.step5_submit_password(EMAIL, PASSWORD, "password-state"), "resume-state"),
        (call.step6_resume_and_get_key("resume-state"), "api-key"),
    ]),
    "trae": ("core.TraeRegister", [
        (call.step1_region(), None),
        (call.step2_send_code(EMAIL), None),
        (call.step3_register(EMAIL, PASSWORD, OTP), "user-id"),
        (call.step4_trae_login(), None),
        (call.step5_get_token(), "trae-token"),
        (call.step6_check_login(), {"Region": "fixture-region", "AIPayHost": "pay-host"}),
        (call.step7_create_order("trae-token"), "checkout"),
    ]),
    "windsurf": ("core.WindsurfClient", [
        (call.fetch_connections(EMAIL), None),
        (call.check_user_login_method(EMAIL), None),
        (call.start_email_signup(EMAIL), "verification-token"),
        (call.complete_email_signup(email=EMAIL, verification_token="verification-token", code=OTP,
                                    password=PASSWORD, name="Baseline User"),
         {"token": "auth", "email": RESULT_EMAIL, "user_id": "user-id"}),
        (call.post_auth("auth"), {"session_token": "session", "account_id": "account-id", "org_id": "org-id"}),
        (call.load_account_state(session_token="session", account_id="account-id", org_id="org-id", fallback_email=EMAIL),
         {"summary": {"account_overview": {"plan_state": "expired"}, "state": "fixture"}}),
    ]),
}
PROTOCOL_WORKERS = {
    "anything": "protocol_mailbox.AnythingProtocolMailboxWorker",
    "chatgpt": "register.RegistrationEngine",
    "grok": "protocol_register.GrokProtocolMailboxWorker",
}


def _run_registration(platform_name, *, executor_type, identity_provider, email, password,
                      extra, mailbox, phone_factory, captcha_factory, config_map, logs):
    from unittest.mock import patch

    from app.platforms.registration_runner import RegistrationRunner
    from app.providers import provider_factory
    from db.config_store import config_store

    merged_extra = {**extra, "identity_provider": identity_provider, "mail_provider": MAIL_PROVIDER}
    with (
        patch.object(provider_factory, "build_phone_callbacks", side_effect=phone_factory),
        patch.object(provider_factory, "create_captcha_solver", side_effect=captcha_factory),
        patch.object(provider_factory, "enabled_captcha_keys", return_value=[CAPTCHA_KEY]),
        patch.object(provider_factory, "has_captcha_configured", side_effect=lambda key, settings: key == CAPTCHA_KEY),
        patch.object(config_store, "get", side_effect=config_map.get),
        patch.object(config_store, "get_all", return_value=config_map),
    ):
        return RegistrationRunner().run(
            platform_name,
            executor_type=executor_type,
            captcha_solver=extra.get("captcha_solver", "auto"),
            proxy=PROXY,
            extra=merged_extra,
            email=email,
            password=password,
            mailbox=mailbox,
            log_fn=logs.append,
        )


@pytest.fixture(autouse=True)
def _offline(monkeypatch):
    from curl_cffi import requests as curl_requests

    def forbidden(*args, **kwargs):
        pytest.fail("registration baseline attempted external I/O", pytrace=False)

    def read_only(original):
        def open_file(file, mode="r", *args, **kwargs):
            if any(flag in mode for flag in "wax+"):
                forbidden()
            return original(file, mode, *args, **kwargs)
        return open_file

    original_os_open = os.open

    def open_fd(path, flags, *args, **kwargs):
        if flags & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND):
            forbidden()
        return original_os_open(path, flags, *args, **kwargs)

    monkeypatch.setattr(builtins, "open", read_only(builtins.open))
    monkeypatch.setattr(io, "open", read_only(io.open))
    monkeypatch.setattr(os, "open", open_fd)
    for owner, method in (
        (socket.socket, "connect"), (socket.socket, "connect_ex"),
        (curl_requests.Session, "request"), (curl_requests.AsyncSession, "request"),
        (subprocess, "Popen"), (os, "mkdir"), (sqlite3.dbapi2, "connect"), (sqlite3, "connect"),
    ):
        monkeypatch.setattr(owner, method, forbidden)


@pytest.fixture
def registration_inputs(monkeypatch):
    mailbox_account = SimpleNamespace(email=EMAIL, external_id=EXTERNAL_ID,
                                      extra={"auth": {"token": MAIL_TOKEN},
                                             "metadata": {"domain": "example.invalid"}, "ignored": True})
    mailbox = Mock(spec_set=["provider_key", "acquire_mailbox", "get_current_ids", "wait_for_code", "wait_for_link"])
    mailbox.provider_key = MAIL_PROVIDER
    mailbox.acquire_mailbox.return_value = mailbox_account
    mailbox.get_current_ids.side_effect = [{"initial"}, {"before-link"}]
    mailbox.wait_for_code.return_value = OTP
    mailbox.wait_for_link.return_value = LINK

    resources = Mock()
    captcha = SimpleNamespace(ensure_ready=resources.captcha_ready)
    resources.captcha_factory.return_value = captcha
    resources.phone.factory.return_value = (resources.phone.request, resources.phone.cleanup)
    resources.phone.request.return_value = PHONE_NUMBER

    def fake_executor(name):
        def build(**kwargs):
            resources.executor_created(name, **kwargs)
            return executor
        return build

    class Executor:
        def __enter__(self):
            resources.executor_enter()
            return self

        def __exit__(self, *exc):
            self.close()

        def close(self):
            resources.executor_close()

    executor = Executor()
    monkeypatch.setattr("platforms.executors.protocol.ProtocolExecutor", fake_executor("ProtocolExecutor"))
    monkeypatch.setattr("platforms.executors.playwright.PlaywrightExecutor", fake_executor("PlaywrightExecutor"))
    inputs = dict(email=EMAIL, password=PASSWORD, extra={}, mailbox=mailbox, logs=[], config_map=CONFIG_MAP,
                  phone_factory=resources.phone.factory, captcha_factory=resources.captcha_factory)
    return SimpleNamespace(arguments=inputs, mailbox=mailbox, mailbox_account=mailbox_account,
                           resources=resources, captcha=captcha, executor=executor)


def _patch_worker(monkeypatch, platform, target, worker, initialize):
    module, name = target.rsplit(".", 1)
    cls = getattr(import_module(f"platforms.{platform}.{module}"), name)

    def fake_init(instance, *args, **kwargs):
        worker(*args, **kwargs)
        initialize(instance, kwargs)

    monkeypatch.setattr(cls, "__init__", fake_init)


def _stub_registration(monkeypatch, platform, executor, identity, inputs, failure=None):
    raw = {"email": RESULT_EMAIL, "password": PASSWORD, **deepcopy(ACCOUNT_SNAPSHOTS[platform][1])}
    worker = Mock()
    go = Mock(side_effect=failure)
    worker.attach_mock(go, "run")

    def record_worker(*args, **kwargs):
        logs = inputs.arguments["logs"]
        for name in ("log_fn", "callback_logger"):
            if name in kwargs:
                message = "fixture worker log"
                previous = len(logs)
                kwargs[name](message)
                assert logs[previous:] == [message]
                kwargs[name] = sentinel.forwarded_log
        return worker(*args, **kwargs)

    if identity == "oauth_browser":
        module = import_module(f"platforms.{platform}.browser_oauth")
        raw.update(password="", account_id="account-id")
        if platform == "trae":
            raw.update(user_id="user-id", token="trae-token", region="fixture-region", final_url="oauth-finish")
        worker.return_value = raw
        monkeypatch.setattr(module, "register_with_browser_oauth", record_worker)
        if platform == "grok":
            oauth_worker = import_module("platforms.grok.protocol_mailbox").GrokProtocolOauthWorker
            monkeypatch.setattr(oauth_worker, "__init__", Mock(side_effect=lambda *a, **kw: pytest.fail("unexpected Grok token exchange")))
        extra = inputs.arguments["extra"]
        expected = dict(proxy=PROXY, oauth_provider="google", email_hint=EMAIL, timeout=321, log_fn=sentinel.forwarded_log,
                        chrome_user_data_dir=extra["chrome_user_data_dir"], chrome_cdp_url=extra["chrome_cdp_url"])
        if platform != "tavily":
            expected["headless"] = executor == "headless"
        return worker, [call(**expected)]

    def run_callbacks(arguments):
        for name, reply in (("otp_callback", GROK_OTP if platform == "grok" else OTP),
                            ("link_callback", LINK), ("verification_link_callback", LINK)):
            if name in arguments:
                assert arguments[name]() == reply

    if executor != "protocol":
        def initialize(instance, kwargs):
            def run(**values):
                if platform in BROWSER_PHONE_CALLBACK:
                    inputs.resources.phone.factory.assert_called_once()
                else:
                    inputs.resources.phone.factory.assert_not_called()
                inputs.resources.phone.cleanup.assert_not_called()
                run_callbacks(kwargs)
                if "phone_callback" in kwargs:
                    assert kwargs["phone_callback"]() == PHONE_NUMBER
                go(**values)
                return raw
            instance.run = run

        expected = dict(headless=executor == "headless", proxy=PROXY, otp_callback=ANY, log_fn=sentinel.forwarded_log)
        values = dict(email=EMAIL, password=PASSWORD)
        if platform in BROWSER_CAPTCHA:
            expected["captcha"] = inputs.captcha
        if platform in BROWSER_PHONE_CALLBACK:
            expected["phone_callback"] = inputs.resources.phone.request
        if platform == "github":
            expected.update(executor_type=executor, keep_open_on_failure=False, max_session_attempts=8, browser_config=CONFIG_MAP)
            raw.update(password="worker-password", cookies=[{"name": "user_session", "value": "session"}])
            del raw["session_cookie"]
        if platform == "tavily":
            expected.update(verification_link_callback=ANY, api_key_timeout=20)
        if platform == "windsurf":
            values["name"] = "Baseline User"
            raw["user_id"] = "user-id"
        if platform == "chatgpt":
            raw["account_id"] = "account-id"
        if platform == "cursor":
            raw["token"] = "cursor-token"
        if platform == "trae":
            raw.update(user_id="user-id", token="trae-token", region="fixture-region")
        _patch_worker(monkeypatch, platform, f"browser_register.{BROWSER_WORKERS[platform]}", record_worker, initialize)
        return worker, [call(**expected), call.run(**values)]

    if platform in PROTOCOL_WORKERS:
        def initialize(instance, kwargs):
            def run(**values):
                run_callbacks(values)
                if platform == "chatgpt":
                    service = kwargs["email_service"]
                    assert service.service_type.value == MAIL_PROVIDER
                    assert service.create_email() == {"email": EMAIL, "service_id": EXTERNAL_ID, "token": EXTERNAL_ID}
                    assert service.get_verification_code(email=instance.email, email_id=EXTERNAL_ID, timeout=120,
                                                         pattern=r"(?<!\d)(\d{6})(?!\d)", otp_sent_at=42) == OTP
                    go(email=instance.email, password=instance.password)
                    return SimpleNamespace(**raw, success=True, account_id="account-id")
                go(**values)
                return raw
            instance.run = run

        expected = dict(proxy=PROXY, log_fn=sentinel.forwarded_log)
        values = dict(email=EMAIL, password=PASSWORD)
        if platform == "anything":
            values = dict(email=EMAIL, link_callback=ANY, referral_code="fixture-referral", language="zh-CN", post_login_redirect=None)
        if platform == "chatgpt":
            expected = dict(email_service=ANY, proxy_url=PROXY, callback_logger=sentinel.forwarded_log)
            raw.update(password="")
        if platform == "grok":
            expected["captcha_solver"] = inputs.captcha
            values["otp_callback"] = ANY
            raw.update(deepcopy(GROK_PROTOCOL_EXTRA))
        _patch_worker(monkeypatch, platform, PROTOCOL_WORKERS[platform], record_worker, initialize)
        return worker, [call(**expected), call.run(**values)]

    target, steps = PROTOCOL_CLIENTS[platform]

    def initialize(instance, kwargs):
        if platform in MANAGED_EXECUTOR:
            inputs.resources.executor_enter.assert_called_once_with()
            inputs.resources.executor_close.assert_not_called()
        for expected_call, reply in steps:
            name, _, _ = expected_call
            method = getattr(worker, name)
            method.return_value = deepcopy(reply)
            setattr(instance, name, method)
        if failure:
            getattr(instance, steps[0][0][0]).side_effect = failure
        if platform == "kiro":
            instance.profile_wf_id = "workflow-id"

    expected = dict(proxy=PROXY, log_fn=sentinel.forwarded_log)
    if platform in MANAGED_EXECUTOR:
        expected = dict(executor=inputs.executor, log_fn=sentinel.forwarded_log)
    if platform == "openblocklabs":
        monkeypatch.setattr(random, "choices", random.Random(0).choices)
    if platform in {"blink", "openblocklabs"}:
        expected = dict(proxy=PROXY)
    if platform == "kiro":
        expected = dict(proxy=PROXY, tag="KIRO")
        # shortcut: import-only Kiro dependencies when unavailable, remove once test environments install them.
        if find_spec("cbor2") is None:
            monkeypatch.setitem(sys.modules, "cbor2", ModuleType("cbor2"))
        if find_spec("jwcrypto") is None:
            package = ModuleType("jwcrypto")
            package.jwk, package.jwe = ModuleType("jwk"), ModuleType("jwe")
            monkeypatch.setitem(sys.modules, "jwcrypto", package)
    if platform == "tavily":
        expected["captcha"] = inputs.captcha
    _patch_worker(monkeypatch, platform, target, record_worker, initialize)
    return worker, [call(**expected), *(expected_call for expected_call, _ in steps)]



def _assert_account(account, platform, executor, identity, extra, started):
    fields, platform_extra = ACCOUNT_SNAPSHOTS[platform]
    expected = dict(email=RESULT_EMAIL, password=PASSWORD, user_id="", region="", token="",
                    status=AccountStatus.REGISTERED, trial_end_time=0) | fields
    if executor == "protocol" and identity == "mailbox":
        if platform in PROTOCOL_CLIENTS and platform != "windsurf":
            expected["email"] = EMAIL
        if platform == "chatgpt":
            platform_extra = CHATGPT_PROTOCOL_EXTRA
        if platform == "grok":
            platform_extra = GROK_PROTOCOL_EXTRA

    identity_snapshot = dict(identity_provider=identity, resolved_email=EMAIL, oauth_provider="",
                             chrome_user_data_dir="", chrome_cdp_url="", metadata={})
    if identity == "mailbox":
        identity_snapshot["mailbox"] = MAIL_SNAPSHOT
        metadata = dict(
            verification_mailbox=MAIL_SNAPSHOT,
            provider_resources=[dict(provider_type="mailbox", provider_key=MAIL_PROVIDER,
                                     resource_id=EXTERNAL_ID, resource_value=EMAIL, credentials=MAIL_CONTEXT)],
        )
    else:
        expected["password"] = ""
        identity_snapshot.update(oauth_provider="google", chrome_user_data_dir=extra["chrome_user_data_dir"],
                                 chrome_cdp_url=extra["chrome_cdp_url"], metadata={"oauth_email_hint": EMAIL})
        metadata = {}
        if platform == "trae":
            platform_extra = {**platform_extra, "final_url": "oauth-finish"}

    assert type(account) is Account
    assert type(account.created_at) is int
    assert started <= account.created_at <= int(time.time())
    assert account.status is expected["status"]
    assert vars(account) == dict(platform=platform, created_at=account.created_at, **expected,
                                 extra={**platform_extra, **metadata, "identity": identity_snapshot})


def _assert_mailbox(inputs, platform, executor, identity):
    expected = []
    if identity == "mailbox":
        account = inputs.mailbox_account
        expected = [call.acquire_mailbox(), call.get_current_ids(account)]
        if executor == "protocol" and platform in PROTOCOL_LINK_KEYWORDS:
            expected += [call.get_current_ids(account), call.wait_for_link(
                account, keyword=PROTOCOL_LINK_KEYWORDS[platform], before_ids={"before-link"},
            )]
        elif executor == "protocol" and platform == "chatgpt":
            expected.append(call.wait_for_code(account, keyword="", **PROTOCOL_OTP_ARGS[platform]))
        else:
            overrides = PROTOCOL_OTP_ARGS if executor == "protocol" else BROWSER_OTP_ARGS
            kwargs = dict(keyword="", before_ids={"initial"}) | overrides.get(platform, {})
            expected.append(call.wait_for_code(account, **kwargs))
            if platform == "tavily" and executor != "protocol":
                expected += [call.get_current_ids(account), call.wait_for_link(account, keyword="", before_ids={"before-link"})]
    assert inputs.mailbox.mock_calls == expected


def _assert_resources(inputs, platform, executor, identity, extra):
    expected = []
    if identity == "mailbox":
        protocol = executor == "protocol"
        if platform in (PROTOCOL_CAPTCHA if protocol else BROWSER_CAPTCHA):
            expected += [call.captcha_factory(CAPTCHA_KEY, {**extra, "identity_provider": identity, "mail_provider": MAIL_PROVIDER}),
                         call.captcha_ready()]
        if protocol and platform in MANAGED_EXECUTOR:
            expected += [call.executor_created("ProtocolExecutor", proxy=PROXY), call.executor_enter(), call.executor_close()]
        if not protocol and platform in BROWSER_PHONE_CALLBACK:
            expected += [call.phone.factory(ANY), call.phone.request(), call.phone.cleanup()]
    assert inputs.resources.mock_calls == expected
    if inputs.resources.phone.factory.called:
        ctx, = inputs.resources.phone.factory.call_args.args
        assert (ctx.platform_name, ctx.executor_type, ctx.proxy) == (platform, executor, PROXY)


SUCCESS_CASES = [
    pytest.param(platform, executor, identity, id=f"{platform}-{executor}-{identity}")
    for platform, (_, mailbox_executors, oauth_executors) in PLATFORMS.items()
    for identity, executors in (("mailbox", mailbox_executors), ("oauth_browser", oauth_executors))
    for executor in executors
]


@pytest.mark.parametrize("platform,executor,identity", SUCCESS_CASES)
def test_registration_snapshot(monkeypatch, registration_inputs, platform, executor, identity):
    inputs = registration_inputs
    extra = inputs.arguments["extra"]
    if platform == "anything":
        extra["anything_referral_code"] = "fixture-referral"
    if platform == "grok":
        inputs.mailbox.wait_for_code.return_value = GROK_OTP
    if identity == "oauth_browser":
        extra.update(oauth_provider="google-oauth2", oauth_email_hint=EMAIL, browser_oauth_timeout="321",
                     chrome_user_data_dir=PROFILE, chrome_cdp_url=CDP_URL)
        inputs.arguments["email"] = None

    worker, expected = _stub_registration(monkeypatch, platform, executor, identity, inputs)
    started = int(time.time())
    account = _run_registration(platform, executor_type=executor, identity_provider=identity, **inputs.arguments)

    assert worker.mock_calls == expected
    if platform == "cursor" and executor == "protocol":
        assert worker.step3_submit_password.call_args.args[3] is inputs.captcha
    if platform == "github":
        assert "GitHub risk tip: mail provider 'fixture-mail' may be rejected; prefer outlook_email_api" in inputs.arguments["logs"]
    if executor == "protocol" and identity == "mailbox":
        if platform == "blink":
            assert "等待魔法链接..." in inputs.arguments["logs"]
        elif platform == "openblocklabs":
            assert f"注册成功: {EMAIL}" in inputs.arguments["logs"]
        elif platform == "kiro":
            assert f"========== 开始注册: {EMAIL} ==========" in inputs.arguments["logs"]
    _assert_mailbox(inputs, platform, executor, identity)
    _assert_resources(inputs, platform, executor, identity, extra)
    _assert_account(account, platform, executor, identity, extra, started)


@pytest.mark.parametrize("reuse", [{"chrome_user_data_dir": PROFILE}, {"chrome_cdp_url": CDP_URL}], ids=["profile", "cdp"])
def test_chatgpt_headless_oauth_accepts_either_reuse_setting(monkeypatch, registration_inputs, reuse):
    inputs = registration_inputs
    extra = inputs.arguments["extra"]
    extra.update(chrome_user_data_dir="", chrome_cdp_url="", oauth_provider="google", oauth_email_hint=EMAIL,
                 browser_oauth_timeout=321)
    extra.update(reuse)
    worker, expected = _stub_registration(monkeypatch, "chatgpt", "headless", "oauth_browser", inputs)
    started = int(time.time())
    account = _run_registration("chatgpt", executor_type="headless", identity_provider="oauth_browser", **inputs.arguments)
    assert worker.mock_calls == expected
    _assert_mailbox(inputs, "chatgpt", "headless", "oauth_browser")
    _assert_resources(inputs, "chatgpt", "headless", "oauth_browser", extra)
    _assert_account(account, "chatgpt", "headless", "oauth_browser", extra, started)


REJECTED_MODES = [
    pytest.param(platform, executor, identity, id=f"{platform}-{executor}-{identity}")
    for platform, (_, mailbox_executors, oauth_executors) in PLATFORMS.items()
    for identity, allowed in (("mailbox", mailbox_executors), ("oauth_browser", oauth_executors))
    for executor in EXECUTORS
    if executor not in allowed
]


@pytest.mark.parametrize("platform,executor,identity", REJECTED_MODES + [
    pytest.param("chatgpt", "unknown", "mailbox", id="unknown-executor"),
    pytest.param("chatgpt", "protocol", "unknown", id="unknown-identity"),
    pytest.param("chatgpt", "headless", "oauth_browser", id="missing-browser-reuse"),
])
def test_registration_rejects_mode(registration_inputs, platform, executor, identity):
    from platforms.registration import BrowserReuseRequiredError, RegistrationUnsupportedError

    display, mailbox_executors, oauth_executors = PLATFORMS[platform]
    if executor not in mailbox_executors:
        error = NotImplementedError
        message = f"{display} 暂不支持 '{executor}' 执行器，当前支持: {mailbox_executors}"
    elif identity == "unknown" or not oauth_executors:
        error = NotImplementedError
        modes = ["mailbox", "oauth_browser"] if oauth_executors else ["mailbox"]
        message = f"{display} 暂不支持 identity_provider='{identity}'，当前支持: {modes}"
    elif platform == "chatgpt":
        error = BrowserReuseRequiredError
        message = "ChatGPT 无头 OAuth 需要配置 chrome_user_data_dir 或 chrome_cdp_url，以便复用本机已登录的浏览器会话"
    else:
        error = RegistrationUnsupportedError
        message = f"{display} 当前 OAuth 仅支持 executor_type={', '.join(oauth_executors)}"

    with pytest.raises(error) as caught:
        _run_registration(platform, executor_type=executor, identity_provider=identity, **registration_inputs.arguments)
    assert type(caught.value) is error
    assert str(caught.value) == message
    assert registration_inputs.mailbox.mock_calls == []
    assert registration_inputs.resources.mock_calls == []


@pytest.mark.parametrize("executor", EXECUTORS)
@pytest.mark.parametrize("email", [None, EMAIL], ids=["missing-email", "missing-mailbox"])
def test_registration_requires_mailbox_identity(registration_inputs, executor, email):
    from platforms.registration import IdentityResolutionError

    inputs = registration_inputs
    inputs.arguments.update(email=email, mailbox=None)
    error = IdentityResolutionError if email else ValueError
    if not email:
        message = "ChatGPT 注册流程未获取到可用邮箱，请提供 email 或配置支持的 identity_provider"
    elif executor == "protocol":
        message = "ChatGPT 注册流程依赖 mailbox provider，当前未获取到邮箱账号"
    else:
        message = "ChatGPT 浏览器邮箱注册依赖 mailbox provider"
    with pytest.raises(error) as caught:
        _run_registration("chatgpt", executor_type=executor, identity_provider="mailbox", **inputs.arguments)
    assert type(caught.value) is error
    assert str(caught.value) == message
    assert inputs.resources.mock_calls == []


def test_tavily_headed_oauth_requires_browser_reuse(monkeypatch, registration_inputs):
    from platforms.tavily import browser_oauth

    browser = Mock(side_effect=AssertionError("unexpected Tavily browser startup"))
    monkeypatch.setattr(browser_oauth, "OAuthBrowser", browser)
    inputs = registration_inputs
    inputs.arguments["extra"].update(oauth_provider="google", chrome_user_data_dir="", chrome_cdp_url="")
    with pytest.raises(RuntimeError) as caught:
        _run_registration("tavily", executor_type="headed", identity_provider="oauth_browser", **inputs.arguments)
    assert type(caught.value) is RuntimeError
    assert str(caught.value) == "Tavily OAuth 需要复用本机浏览器会话，请配置 chrome_user_data_dir 或 chrome_cdp_url"
    browser.assert_not_called()
    _assert_mailbox(inputs, "tavily", "headed", "oauth_browser")
    _assert_resources(inputs, "tavily", "headed", "oauth_browser", {})


def test_chatgpt_oauth_requires_complete_credentials(monkeypatch, registration_inputs):
    inputs = registration_inputs
    extra = inputs.arguments["extra"]
    extra.update(oauth_provider="google", browser_oauth_timeout=321, chrome_user_data_dir=PROFILE, chrome_cdp_url="")
    worker, expected = _stub_registration(monkeypatch, "chatgpt", "headed", "oauth_browser", inputs)
    del worker.return_value["refresh_token"], worker.return_value["id_token"]
    with pytest.raises(RuntimeError) as caught:
        _run_registration("chatgpt", executor_type="headed", identity_provider="oauth_browser", **inputs.arguments)
    assert type(caught.value) is RuntimeError
    assert str(caught.value) == "ChatGPT 注册未完成完整 OAuth callback，缺少: refresh_token, id_token"
    assert worker.mock_calls == expected
    _assert_mailbox(inputs, "chatgpt", "headed", "oauth_browser")
    _assert_resources(inputs, "chatgpt", "headed", "oauth_browser", extra)


@pytest.mark.parametrize("platform,method,message,worker_calls", [
    ("tavily", "wait_for_code", "等待验证码超时 (120s)", 4),
    ("blink", "wait_for_link", "等待验证链接超时 (120s)", 2),
])
@pytest.mark.parametrize("typed_timeout", [False, True], ids=["mailbox-timeout", "otp-timeout-error"])
def test_protocol_registration_propagates_mail_timeout(
    monkeypatch, registration_inputs, platform, method, message, worker_calls, typed_timeout,
):
    from platforms.registration import OtpTimeoutError

    inputs = registration_inputs
    # Mailbox providers currently raise TimeoutError. Also snapshot a propagated OtpTimeoutError.
    failure = (OtpTimeoutError if typed_timeout else TimeoutError)(message)

    def time_out(*args, **kwargs):
        if platform == "tavily":
            inputs.resources.executor_enter.assert_called_once_with()
            inputs.resources.executor_close.assert_not_called()
        raise failure

    getattr(inputs.mailbox, method).side_effect = time_out
    worker, expected = _stub_registration(monkeypatch, platform, "protocol", "mailbox", inputs)
    with pytest.raises(type(failure)) as caught:
        _run_registration(platform, executor_type="protocol", identity_provider="mailbox", **inputs.arguments)
    assert caught.value is failure
    assert str(caught.value) == message
    assert worker.mock_calls == expected[:worker_calls]
    _assert_mailbox(inputs, platform, "protocol", "mailbox")
    _assert_resources(inputs, platform, "protocol", "mailbox", {})


@pytest.mark.parametrize("platform,executor", [("chatgpt", "headed"), ("cerebras", "protocol")])
def test_registration_cleans_up_after_worker_failure(monkeypatch, registration_inputs, platform, executor):
    inputs = registration_inputs
    failure = RuntimeError("synthetic registration failure")
    worker, expected = _stub_registration(monkeypatch, platform, executor, "mailbox", inputs, failure)
    with pytest.raises(RuntimeError) as caught:
        _run_registration(platform, executor_type=executor, identity_provider="mailbox", **inputs.arguments)
    assert caught.value is failure
    assert worker.mock_calls == (expected if executor != "protocol" else expected[:2])
    _assert_resources(inputs, platform, executor, "mailbox", {})


def test_registration_rejects_unconfigured_captcha(registration_inputs):
    from platforms.registration import CaptchaConfigurationError

    inputs = registration_inputs
    inputs.arguments["extra"]["captcha_solver"] = "missing-provider"
    with pytest.raises(CaptchaConfigurationError) as caught:
        _run_registration("tavily", executor_type="protocol", identity_provider="mailbox", **inputs.arguments)
    assert type(caught.value) is CaptchaConfigurationError
    assert str(caught.value) == "missing-provider 未配置，无法创建验证码解决器"
    assert inputs.mailbox.mock_calls == [call.acquire_mailbox(), call.get_current_ids(inputs.mailbox_account)]
    assert inputs.resources.mock_calls == []
