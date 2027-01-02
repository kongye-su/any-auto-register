"""Account operations through the public runtime, with an isolated SQLite database."""
from copy import deepcopy
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from importlib import import_module, util
import os
import socket
import subprocess
import sys
from types import ModuleType, SimpleNamespace
from unittest.mock import Mock, call

import pytest
import requests
from curl_cffi import requests as curl_requests
from sqlmodel import Session

from app.platforms.platform_runtime import PlatformRuntime
from app.providers import provider_factory
from core.schemas import Account, ActionExecutionResult
from db.database import (
    AccountCredentialModel,
    AccountModel,
    AccountOAuthCredentialModel,
    AccountSubscriptionModel,
    engine,
)


EMAIL = "baseline@example.invalid"
REMOTE_EMAIL = "remote@example.invalid"
CHECKOUT = "https://checkout.example.invalid/session"
RESET_AT = "2030-01-01T00:00:00Z"
CEREBRAS_KEY = "offline-" + "cerebras-1234"

ANYTHING_ORG = dict(id="organization", plan="PRO", planCredits=50)
ANYTHING_OVERVIEW = dict(
    plan="PRO", plan_id="", plan_state="subscribed", plan_credits="50", usage_total="0",
    remaining_credits="50", organization_id="organization", organization_name="",
    stripe_product_id="", stripe_subscription_interval="", project_group_id="", cashier_url="",
)
ANYTHING_STATE = ANYTHING_OVERVIEW | dict(
    valid=True, email=REMOTE_EMAIL, user_id="remote-user", revenue_cat_product_id="",
    checkout_lookup="usage_pro_price_20_monthly", usage={}, account_overview=ANYTHING_OVERVIEW,
)

BLINK_WORKSPACE = dict(id="workspace", slug="baseline", tier="pro")
BLINK_USAGE = dict(daily_credits_limit=10)
BLINK_USER = dict(email=REMOTE_EMAIL, usage=BLINK_USAGE)
BLINK_OVERVIEW = dict(
    remote_email=REMOTE_EMAIL, workspace_id="workspace", workspace_slug="baseline", workspace_name="",
    customer_id="", plan="pro", plan_name="pro", plan_state="subscribed", membership_type="pro",
    plan_type="", is_personal=False, member_count=0, cancel_at_period_end=False, cancel_at="",
    referral_code="", daily_credits_used=0, daily_credits_limit=10, monthly_credits_used=0,
    monthly_credits_limit=0, billing_period_credits_used=0, billing_period_credits_limit=0,
    billing_period_start=0, billing_period_end=0, enable_usage_based_pricing=False,
    geo_country_code="", geo_country_name="", geo_city="", chips=["PRO", "日额度 10"],
)
BLINK_STATE = dict(
    valid=True, message="当前套餐: PRO，日额度 10", remote_user=BLINK_USER, workspace=BLINK_WORKSPACE,
    usage=BLINK_USAGE, tier="pro", workspace_id="workspace", workspace_slug="baseline", customer_id="",
    referral_code="", billing_period_credits_limit=0, daily_credits_limit=10, monthly_credits_limit=0,
    account_overview=BLINK_OVERVIEW,
)

CHATGPT_STATE = dict(
    platform="chatgpt", session_token_present=True, valid=True,
    profile=dict(email=REMOTE_EMAIL), subscription_status="plus",
    quota_note="ChatGPT 未公开稳定的剩余额度接口，当前返回订阅状态和账号 profile 信息。",
)
CURSOR_USER = dict(email=REMOTE_EMAIL, sub="cursor-user")
CURSOR_BILLING = dict(trialEligible=True, trialLengthDays=7, membershipType="free")
CURSOR_USAGE = {
    "startOfMonth": "2029-12-01T00:00:00Z",
    "model-a": dict(numRequests=3, numRequestsTotal=5, numTokens=10, maxRequestUsage=12, maxTokenUsage=100),
    "model-b": dict(numRequests=2, numRequestsTotal=2, numTokens=7),
}
CURSOR_MODELS = {
    "model-a": dict(num_requests=3, num_requests_total=5, num_tokens=10, remaining_requests=9, remaining_tokens=90),
    "model-b": dict(num_requests=2, num_requests_total=2, num_tokens=7, remaining_requests=None, remaining_tokens=None),
}
CURSOR_NOTE = "Cursor 可查询 usage，但部分账号只返回已用量；maxRequestUsage/maxTokenUsage 可能为空，无法保证总能计算剩余额度。"
CURSOR_STATE = dict(
    valid=True, remote_user=CURSOR_USER, billing_info=CURSOR_BILLING, has_valid_payment_method=False,
    trial_eligible=True, trial_length_days=7, membership_type="free", usage_info=CURSOR_USAGE,
    usage_summary=dict(
        start_of_month="2029-12-01T00:00:00Z", has_any_limit=True,
        models={
            "model-a": CURSOR_MODELS["model-a"] | dict(max_request_usage=12, max_token_usage=100),
            "model-b": CURSOR_MODELS["model-b"] | dict(max_request_usage=None, max_token_usage=None),
        },
    ),
    quota_note=CURSOR_NOTE,
)
CURSOR_OVERVIEW = dict(
    platform="cursor", valid=True, actual_email=REMOTE_EMAIL, trial_eligible=True, trial_length_days=7,
    has_valid_payment_method=False, usage_models=[
        dict(model="model-a", **CURSOR_MODELS["model-a"]), dict(model="model-b", **CURSOR_MODELS["model-b"]),
    ],
    chips=["有效", "可试用", "7天试用", "未绑卡", "model-a 3次 / 剩9", "model-b 2次"], quota_note=CURSOR_NOTE,
)

KIRO_REFRESH = dict(accessToken="kiro-new-access", refreshToken="kiro-new-refresh", expiresIn=7200)
KIRO_PORTAL = dict(
    available=True, user_id="kiro-user", profile_arn="kiro-profile", user_info=dict(email=REMOTE_EMAIL, status="ACTIVE"),
    usage_limits=dict(
        nextDateReset=RESET_AT, daysUntilReset=0,
        subscriptionInfo=dict(subscriptionTitle="Kiro Free", type="FREE"),
        usageBreakdownList=[dict(
            resourceType="CREDIT", displayName="Credits", currentUsage=4, usageLimit=10,
            freeTrialInfo=dict(freeTrialStatus="ACTIVE", freeTrialExpiry=RESET_AT, currentUsage=1, usageLimit=3),
        )],
    ),
    available_subscription_plans={},
)
KIRO_BREAKDOWN = dict(
    display_name="Credits", current_usage=4, usage_limit=10, remaining_usage=6,
    trial_status="ACTIVE", trial_expiry=RESET_AT, trial_remaining_usage=2,
)
KIRO_NOTE = "Kiro 可通过 Web Portal 查询订阅、试用与 credits 用量，但依赖 sessionToken 浏览器会话；若缺少会话则只能返回 token 刷新校验结果。"
KIRO_STATE = dict(
    access_token="kiro-new-access", accessToken="kiro-new-access", remote_validation=dict(ok=True, expiresIn=7200),
    portal_user=KIRO_PORTAL["user_info"], usage_limits=KIRO_PORTAL["usage_limits"], available_subscription_plans={},
    usage_summary=dict(
        user_email=REMOTE_EMAIL, user_status="ACTIVE", user_id="kiro-user", plan_title="Kiro Free",
        subscription_type="FREE", upgrade_capability=None, overage_capability=None, overage_enabled=None,
        next_reset_at=RESET_AT, days_until_reset=0, breakdowns=[KIRO_BREAKDOWN | dict(
            resource_type="CREDIT", display_name_plural=None, unit=None, current_overages=None, overage_cap=None,
            overage_rate=None, next_reset_at=None, trial_current_usage=1, trial_usage_limit=3,
        )], plans=[],
    ),
    portal_session=dict(has_session_token=True, user_id="kiro-user", profile_arn="kiro-profile", available=True, error=""),
    quota_note=KIRO_NOTE,
)
KIRO_OVERVIEW = dict(
    platform="kiro", actual_email=REMOTE_EMAIL, next_reset_at=RESET_AT, days_until_reset=0,
    usage_breakdowns=[KIRO_BREAKDOWN], chips=["重置 0 天", "Credits 4/10 · ACTIVE"], quota_note=KIRO_NOTE,
)

TRAE_USER = dict(id="trae-user", email=REMOTE_EMAIL, plan="pro")
WINDSURF_OVERVIEW = dict(plan="free", prompt_credits_limit=25, chips=["Free"])
WINDSURF_STATE = dict(valid=True, prompt_credits_limit=25, account_overview=WINDSURF_OVERVIEW)
WINDSURF_AUTH = dict(session_token="old-session", auth_token="old-auth", account_id="old-account", org_id="old-org")
WINDSURF_REFRESH = dict(session_token="new-session", account_id="new-account")
WINDSURF_BROWSER = dict(checkout_url=CHECKOUT, cashier_url=CHECKOUT)


@dataclass(frozen=True)
class StoredAccount:
    account_type: str = "account_only"
    credentials: dict | None = None
    oauth: tuple[str, str, dict] | None = None
    plan: str | None = None
    subscription_status: str | None = None

    def __post_init__(self):
        if self.plan is not None and self.subscription_status is None:
            object.__setattr__(self, "subscription_status", "free")


EXTRA = {
    "blink": dict(id_token="old-id", firebase_refresh_token="old-firebase"),
    "chatgpt": dict(session_token="chatgpt-session"),
    "kiro": dict(refreshToken="kiro-old-refresh", clientId="kiro-client", clientSecret="kiro-secret", sessionToken="kiro-session"),
    "windsurf": WINDSURF_AUTH,
}
INITIAL = {
    "cerebras": StoredAccount("with_credentials", dict(api_key=CEREBRAS_KEY)),
    "chatgpt": StoredAccount("with_credentials", oauth=("old-access", "old-refresh", {"id_token": "existing-id"})),
    "cursor": StoredAccount("with_credentials", dict(session_token="cursor-session")),
    "trae": StoredAccount("with_credentials", dict(token="trae-token")),
}


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail("account operations baseline attempted external I/O", pytrace=False)

    for owner, method in (
        (socket, "getaddrinfo"), (socket.socket, "connect"), (socket.socket, "connect_ex"),
        (requests.Session, "request"), (curl_requests.Session, "request"), (curl_requests.AsyncSession, "request"),
        (subprocess, "Popen"),
    ):
        monkeypatch.setattr(owner, method, forbidden)
    if hasattr(os, "startfile"):
        monkeypatch.setattr(os, "startfile", forbidden)
    monkeypatch.setattr(provider_factory, "create_captcha_solver", forbidden)
    monkeypatch.setattr(provider_factory, "proxy_pool", None)


@pytest.fixture
def patch_reply(monkeypatch):
    def patch(owner, method, reply):
        def respond(*args, **kwargs):
            if isinstance(reply, Exception):
                raise deepcopy(reply)
            return deepcopy(reply)

        mocked = Mock(side_effect=respond)
        monkeypatch.setattr(owner, method, mocked)
        return mocked

    return patch


@pytest.fixture
def kiro_core(monkeypatch):
    # shortcut: stub missing Kiro imports only, remove once test environments install both dependencies.
    name = "platforms.kiro.core"
    with monkeypatch.context() as imports:
        missing = [package for package in ("cbor2", "jwcrypto") if util.find_spec(package) is None]
        for package in missing:
            stub = ModuleType(package)
            if package == "jwcrypto":
                stub.jwk, stub.jwe = ModuleType("jwk"), ModuleType("jwe")
            imports.setitem(sys.modules, package, stub)
        cached = name in sys.modules
        module = import_module(name)
        try:
            yield module
        finally:
            if missing and not cached:
                sys.modules.pop(name)
                delattr(sys.modules["platforms.kiro"], "core")


@pytest.fixture
def account_id(platform):
    initial = INITIAL.get(platform, StoredAccount())
    with Session(engine) as session:
        account = AccountModel(platform=platform, email=EMAIL, password="baseline-password", account_type=initial.account_type)
        account.set_extra(deepcopy(EXTRA.get(platform, {})))
        session.add(account)
        session.flush()
        if initial.credentials is not None:
            credentials = AccountCredentialModel(account_id=account.id)
            credentials.set_data(deepcopy(initial.credentials))
            session.add(credentials)
        if initial.oauth is not None:
            access, refresh, extra = initial.oauth
            oauth = AccountOAuthCredentialModel(account_id=account.id, access_token=access, refresh_token=refresh)
            oauth.set_extra(deepcopy(extra))
            session.add(oauth)
        id_ = account.id
        session.commit()
    return id_


def stored_account(account_id):
    with Session(engine) as session:
        account = session.get(AccountModel, account_id)
        credentials = session.get(AccountCredentialModel, account_id)
        oauth = session.get(AccountOAuthCredentialModel, account_id)
        subscription = session.get(AccountSubscriptionModel, account_id)
        return StoredAccount(
            account.account_type,
            credentials.get_data() if credentials else None,
            (oauth.access_token, oauth.refresh_token, oauth.get_extra()) if oauth else None,
            subscription.subscription_plan if subscription else None,
            subscription.subscription_status if subscription else None,
        )


@pytest.fixture
def anything(patch_reply):
    from platforms.anything.core import AnythingClient

    patch_reply(AnythingClient, "fetch_account_state", dict(
        me=dict(id="remote-user", email=REMOTE_EMAIL), organizations=[ANYTHING_ORG], access_token="anything-access",
    ))
    patch_reply(AnythingClient, "create_checkout_session_with_lookup", dict(url=CHECKOUT, lookup="baseline-lookup"))


@pytest.fixture
def blink(patch_reply):
    from platforms.blink.core import BlinkRegister

    patch_reply(BlinkRegister, "fetch_session_data", dict(user=BLINK_USER, workspace=BLINK_WORKSPACE))
    patch_reply(BlinkRegister, "refresh_auth_session", dict(id_token="new-id", session_token="new-session"))
    patch_reply(BlinkRegister, "create_checkout", dict(url=CHECKOUT, sessionId="blink-checkout"))
    patch_reply(BlinkRegister, "create_api_key", dict(id="key-id", key_prefix="prefix", key_value="blink-key"))


@pytest.fixture
def cerebras(monkeypatch):
    def models(session, method, url, **kwargs):
        assert (method, url) == ("GET", "https://api.cerebras.ai/v1/models")
        assert kwargs["headers"]["authorization"] == "Bearer " + CEREBRAS_KEY
        return SimpleNamespace(status_code=200, text="", headers={})

    monkeypatch.setattr(curl_requests.Session, "request", models)


@pytest.fixture
def chatgpt(monkeypatch, patch_reply):
    from platforms.chatgpt import account_status, cpa_upload, payment, token_refresh

    patch_reply(account_status, "fetch_chatgpt_account_state", CHATGPT_STATE)
    patch_reply(token_refresh.TokenRefreshManager, "refresh_account", token_refresh.TokenRefreshResult(
        success=True, access_token="new-access", refresh_token="new-refresh",
    ))
    patch_reply(payment, "generate_plus_link", CHECKOUT)
    patch_reply(payment, "generate_team_link", CHECKOUT + "/team")
    open_checkout = patch_reply(payment, "open_url_incognito", True)

    def unexpected_upload(*args, **kwargs):
        pytest.fail("baseline upload actions reject before calling the uploader", pytrace=False)

    monkeypatch.setattr(cpa_upload, "upload_to_cpa", unexpected_upload)
    monkeypatch.setattr(cpa_upload, "upload_to_team_manager", unexpected_upload)
    return open_checkout


@pytest.fixture
def cursor(patch_reply):
    from platforms.cursor import core

    patch_reply(core, "get_cursor_user_info", CURSOR_USER)
    patch_reply(core, "get_cursor_billing_info", CURSOR_BILLING)
    patch_reply(core, "has_cursor_valid_payment_method", False)
    patch_reply(core, "get_cursor_usage", CURSOR_USAGE)
    patch_reply(core, "generate_cursor_checkout_link", CHECKOUT)


@pytest.fixture
def kiro(kiro_core, patch_reply):
    patch_reply(kiro_core, "refresh_kiro_token", (True, KIRO_REFRESH))
    return patch_reply(kiro_core, "get_kiro_portal_state", KIRO_PORTAL)


@pytest.fixture
def trae(patch_reply):
    from platforms.trae import core

    patch_reply(core, "get_trae_user_info", TRAE_USER)
    patch_reply(core.TraeRegister, "step4_trae_login", None)
    patch_reply(core.TraeRegister, "step5_get_token", "")
    return patch_reply(core.TraeRegister, "step7_create_order", CHECKOUT)


@pytest.fixture
def windsurf(monkeypatch, patch_reply):
    from platforms.windsurf import browser_register, core

    patch_reply(core.WindsurfClient, "load_account_state", {"summary": WINDSURF_STATE})
    patch_reply(core.WindsurfClient, "check_pro_trial_eligibility", True)
    patch_reply(core.WindsurfClient, "post_auth", WINDSURF_REFRESH)
    subscribe = Mock(side_effect=[RuntimeError("HTTP 401: expired"), dict(checkout_url=CHECKOUT)])
    monkeypatch.setattr(core.WindsurfClient, "subscribe_to_plan", subscribe)
    browser = patch_reply(browser_register, "generate_checkout_link_via_windsurf_ui", WINDSURF_BROWSER)
    return subscribe, browser


CHATGPT_LINK = "Payment link generated, opening browser with credentials..."
WINDSURF_LINK = dict(
    url=CHECKOUT, cashier_url=CHECKOUT, checkout_url=CHECKOUT, payment_channel="checkout", trial_eligible=True,
    session_refreshed=True, session_token="new-session", auth_token="old-auth", account_id="new-account",
    org_id="old-org", message="Windsurf Pro Trial Stripe link generated",
)
KIRO_ACCESS = StoredAccount("with_credentials", dict(accessToken="kiro-new-access"), ("kiro-new-access", "", {}))


def actions(platform, ids, result, *, params=None, stored=None, overview=None, variant=""):
    if stored is None:
        stored = INITIAL.get(platform, StoredAccount())
    return [
        pytest.param(platform, id_, params or {}, result, stored, overview, id=f"{platform}-{id_}{variant}")
        for id_ in ids.split()
    ]


ACTION_CASES = [
    *actions("anything", "get_account_state get_user_info", ActionExecutionResult(True, ANYTHING_STATE), stored=StoredAccount(plan="PRO")),
    *actions("anything", "generate_checkout_link payment_link get_cashier_url", ActionExecutionResult(True, dict(
        url=CHECKOUT, cashier_url=CHECKOUT, lookup="baseline-lookup", organization_id="organization",
        account_state=ANYTHING_STATE, message="Anything 支付链接已生成",
    )), params=dict(lookup="baseline-lookup")),
    *actions("blink", "get_account_state", ActionExecutionResult(True, BLINK_STATE),
             stored=StoredAccount("with_credentials", dict(workspace_id="workspace"), plan="")),
    *actions("blink", "get_user_info", ActionExecutionResult(True, BLINK_STATE),
             stored=StoredAccount("with_credentials", dict(workspace_id="workspace"))),
    *actions("blink", "generate_checkout_link payment_link get_cashier_url", ActionExecutionResult(True, dict(
        url=CHECKOUT, cashier_url=CHECKOUT, session_id="blink-checkout", workspace_id="workspace", workspace_slug="baseline",
        plan_id="pro", price_id="baseline-price", account_state=BLINK_STATE, message="Blink Pro 支付链接已生成",
    )), params=dict(price_id="baseline-price"), stored=StoredAccount("with_credentials", dict(workspace_id="workspace"))),
    *actions("blink", "create_api_key", ActionExecutionResult(True, dict(
        id="key-id", name="Build Key", key_prefix="prefix", key_value="blink-key", api_key="blink-key", workspace_id="workspace",
        workspace_slug="baseline", message="Blink API Key 已创建",
    )), params=dict(name="Build Key"), stored=StoredAccount("with_credentials", dict(api_key="blink-key", workspace_id="workspace"))),
    *actions("cerebras", "get_account_state", ActionExecutionResult(True, dict(valid=True, api_key_preview="offline-" + "...1234")),
             stored=replace(INITIAL["cerebras"], plan="")),
    *actions("chatgpt", "query_state", ActionExecutionResult(True, CHATGPT_STATE), stored=replace(INITIAL["chatgpt"], plan="")),
    *actions("chatgpt", "refresh_token", ActionExecutionResult(True, dict(
        access_token="new-access", refresh_token="new-refresh", account_state=CHATGPT_STATE,
    )), stored=replace(INITIAL["chatgpt"], oauth=("new-access", "new-refresh", {"id_token": "existing-id"}))),
    *actions("chatgpt", "generate_link", ActionExecutionResult(True, dict(url=CHECKOUT, message=CHATGPT_LINK))),
    *actions("chatgpt", "generate_link", ActionExecutionResult(True, dict(url=CHECKOUT + "/team", message=CHATGPT_LINK)),
             params=dict(plan="team", country="JP"), variant="-team"),
    *actions("chatgpt", "upload_cpa", ActionExecutionResult(False, error="Capability upload_cpa not implemented for ChatGPT")),
    *actions("chatgpt", "upload_tm", ActionExecutionResult(False, error="Capability upload_tm not implemented for ChatGPT")),
    *actions("cursor", "get_account_state query_state", ActionExecutionResult(True, CURSOR_STATE),
             stored=replace(INITIAL["cursor"], plan=""), overview=CURSOR_OVERVIEW),
    *actions("cursor", "get_user_info", ActionExecutionResult(True, CURSOR_STATE)),
    *actions("cursor", "generate_trial_link generate_link", ActionExecutionResult(True, dict(
        url=CHECKOUT, message="7 天 Cursor Pro 试用链接已生成", billing_info=CURSOR_BILLING, trial_eligible=True, trial_length_days=7,
    ))),
    *actions("kiro", "refresh_token", ActionExecutionResult(True, dict(
        access_token="kiro-new-access", accessToken="kiro-new-access", refreshToken="kiro-new-refresh",
    )), stored=replace(KIRO_ACCESS, credentials=dict(accessToken="kiro-new-access", refreshToken="kiro-new-refresh"))),
    *actions("kiro", "get_account_state query_state", ActionExecutionResult(True, KIRO_STATE),
             stored=replace(KIRO_ACCESS, plan=""), overview=KIRO_OVERVIEW),
    *actions("trae", "get_user_info", ActionExecutionResult(True, TRAE_USER), stored=replace(INITIAL["trae"], plan="pro")),
    *actions("trae", "get_cashier_url", ActionExecutionResult(True, dict(cashier_url=CHECKOUT, message="请在浏览器中打开升级链接完成 Pro 订阅"))),
    *actions("windsurf", "query_state", ActionExecutionResult(True, WINDSURF_STATE | dict(
        quota_note="Windsurf quota from website application/proto interface; currently parsing Prompt Credits and Flow Action Credits limits and remaining percentages.",
    )), stored=StoredAccount(plan="")),
    *actions("windsurf", "check_trial", ActionExecutionResult(True, dict(trial_eligible=True, message="Eligible"))),
    *actions("windsurf", "payment_link generate_trial_link generate_link", ActionExecutionResult(True, WINDSURF_LINK),
             params=dict(turnstile_token="test-challenge"), stored=StoredAccount("with_credentials", WINDSURF_AUTH | WINDSURF_REFRESH)),
    *actions("windsurf", "payment_link_browser generate_link_browser", ActionExecutionResult(True,
             WINDSURF_BROWSER | dict(message="Windsurf Pro Trial Stripe 链接已生成")), params=dict(headless="true", timeout="42")),
]


def run_action(platform, account_id, action_id, params, overview):
    runtime = PlatformRuntime()
    if overview is None:
        return runtime.execute_action(platform, account_id, action_id, deepcopy(params))

    # shortcut: observe the runtime-consumed overview via profiler until API/DB surfaces the full dict, remove once overview is directly queryable.
    before = datetime.now().astimezone()
    observed = []
    previous = sys.getprofile()

    def collect(frame, event, value):
        if previous:
            previous(frame, event, value)
        if event == "return":
            mod_name = frame.f_globals.get("__name__", "")
            fn_name = frame.f_code.co_name
            if mod_name == "app.platforms.platform_runtime" and fn_name == "_build_account_overview" and isinstance(value, dict):
                observed.append(deepcopy(value))
            elif mod_name.startswith("platforms.") and fn_name == "execute_action" and isinstance(getattr(value, "overview", None), dict):
                observed.append(deepcopy(value.overview))

    sys.setprofile(collect)
    try:
        result = runtime.execute_action(platform, account_id, action_id, deepcopy(params))
    finally:
        sys.setprofile(previous)

    assert observed, "the state action did not produce an account overview"
    actual = observed[-1]
    checked_at = datetime.fromisoformat(actual.pop("checked_at"))
    assert checked_at.utcoffset() == timedelta(0)
    assert before <= checked_at <= datetime.now().astimezone()
    assert actual == overview
    return result


@pytest.mark.parametrize("platform,action_id_,params,expected,stored,overview", ACTION_CASES)
def test_platform_action_result(request, platform, account_id, action_id_, params, expected, stored, overview):
    dependency = request.getfixturevalue(platform)
    assert run_action(platform, account_id, action_id_, params, overview) == expected
    assert stored_account(account_id) == stored

    if platform == "chatgpt" and action_id_ == "generate_link":
        dependency.assert_called_once_with(expected.data["url"], "__Secure-next-auth.session-token=chatgpt-session")
    if platform == "kiro" and overview:
        dependency.assert_called_once_with("kiro-new-access", "kiro-session", profile_arn="")
    if platform == "trae" and action_id_ == "get_cashier_url":
        dependency.assert_called_once_with("trae-token")
    if platform == "windsurf" and action_id_ in {"payment_link", "generate_trial_link", "generate_link"}:
        subscribe, _ = dependency
        assert subscribe.call_args_list == [
            call("old-session", account_id="old-account", org_id="old-org", turnstile_token="test-challenge"),
            call("new-session", account_id="new-account", org_id="old-org", turnstile_token="test-challenge"),
        ]
    if platform == "windsurf" and action_id_ in {"payment_link_browser", "generate_link_browser"}:
        _, browser = dependency
        browser.assert_called_once()
        assert {k: browser.call_args.kwargs[k] for k in ("timeout", "headless")} == dict(timeout=42, headless=True)


@pytest.mark.parametrize("platform,error", [
    ("anything", "未知操作: {id}"),
    ("blink", "未知操作: {id}"),
    ("cerebras", "未知操作: {id}"),
    ("chatgpt", "Platform chatgpt does not support action: {id}"),
    ("cursor", "未知操作: {id}"),
    ("github", "Unknown action: {id}"),
    ("grok", "未知操作: {id}"),
    ("kiro", "未知操作: {id}"),
    ("openblocklabs", "Platform openblocklabs does not support action: {id}"),
    ("tavily", "Platform tavily does not support action: {id}"),
    ("trae", "未知操作: {id}"),
    ("windsurf", "Platform windsurf does not support action: {id}"),
])
def test_unknown_action(platform, account_id, error):
    action_id_ = "unknown-baseline-action"
    assert PlatformRuntime().execute_action(platform, account_id, action_id_, {}) == ActionExecutionResult(
        False, {"error_type": "not_supported"}, error.format(id=action_id_),
    )
    assert stored_account(account_id) == INITIAL.get(platform, StoredAccount())


@pytest.mark.parametrize("platform", ["chatgpt"])
@pytest.mark.parametrize("action_id_", ["get_account_state", "payment_link"])
def test_chatgpt_listed_action_rejection(platform, account_id, action_id_):
    assert PlatformRuntime().execute_action(platform, account_id, action_id_, {}) == ActionExecutionResult(
        False, {"error_type": "not_supported"}, f"Platform chatgpt does not support action: {action_id_}",
    )
    assert stored_account(account_id) == INITIAL[platform]


@pytest.mark.parametrize("platform,exists", [("cursor", False), ("chatgpt", True)], ids=["missing", "wrong-platform"])
def test_action_account_not_found(platform, account_id, exists):
    assert PlatformRuntime().execute_action("cursor", account_id if exists else account_id + 1, "get_account_state", {}) == (
        ActionExecutionResult(False, error="账号不存在")
    )
    assert stored_account(account_id) == INITIAL[platform]


@pytest.mark.parametrize("status,overview", [
    ("plus", dict(plan="plus", plan_name="plus", check_source="usage", subscription_status="subscribed", chatgpt_usage={"remaining": 6})),
    ("expired", dict(plan="expired", plan_name="expired", check_source="usage", chatgpt_usage={"remaining": 6})),
    (None, {}),
], ids=["proxy-then-direct", "expired", "all-upstreams-fail"])
def test_chatgpt_validity(monkeypatch, status, overview):
    from platforms.chatgpt import payment

    proxy = "http://proxy.example.invalid:8080"
    pool = Mock(spec_set=["get_next", "report_fail", "report_success"])
    pool.get_next.return_value = proxy
    monkeypatch.setattr(provider_factory, "proxy_pool", pool)

    def status_details(account, *, proxy):
        assert account.access_token == "chatgpt-access"
        if status is None or (status == "plus" and proxy):
            raise OSError("fixture upstream unavailable")
        return dict(status=status, source="usage", usage={"remaining": 6})

    fetch = Mock(side_effect=status_details)
    monkeypatch.setattr(payment, "fetch_subscription_status_details", fetch)
    account = Account("chatgpt", EMAIL, "", token="chatgpt-access")
    assert PlatformRuntime().check_validity(account) == (status == "plus", overview)
    assert [request.kwargs["proxy"] for request in fetch.call_args_list] == ([proxy] if status == "expired" else [proxy, None])
    report = call.report_success(proxy) if status == "expired" else call.report_fail(proxy)
    assert pool.mock_calls == [call.get_next(), report]


@pytest.mark.parametrize("platform,status,reply,expected", [
    pytest.param("github", "valid", dict(username="octo", remote_email=REMOTE_EMAIL), (True, dict(
        plan="unknown", lifecycle_status="registered", check_source="github_settings", username="octo",
        remote_email=REMOTE_EMAIL, check_error_code="",
    )), id="github-valid"),
    pytest.param("github", "valid", {}, (True, dict(
        plan="unknown", lifecycle_status="registered", check_source="github_settings", username="local-user",
        remote_email=EMAIL, check_error_code="",
    )), id="github-local-profile-fallback"),
    pytest.param("github", "invalid", dict(error_code="github.session_expired"), (False, dict(
        check_source="github_settings", check_error_code="github.session_expired", plan="unknown",
    )), id="github-invalid"),
    pytest.param("github", "unknown", {}, "github.network_error", id="github-transient"),
    pytest.param("grok", "valid", dict(plan="basic"), (True, dict(
        plan="basic", check_source="grok_web", check_error_code="", subscription_status="trial",
    )), id="grok-basic"),
    pytest.param("grok", "valid", dict(plan="super"), (True, dict(
        plan="super", check_source="grok_web", check_error_code="", subscription_status="subscribed",
    )), id="grok-super"),
    pytest.param("grok", "valid", {}, (True, dict(
        plan="unknown", check_source="grok_web", check_error_code="",
    )), id="grok-unknown-plan"),
    pytest.param("grok", "invalid", dict(error_code="grok.session_expired"), (False, dict(
        check_source="grok_web", check_error_code="grok.session_expired", check_error="grok.session_expired",
    )), id="grok-invalid"),
    pytest.param("grok", "unknown", {}, "network_error", id="grok-transient"),
])
def test_web_validity(patch_reply, platform, status, reply, expected):
    module = import_module(f"platforms.{platform}.account_status")
    client = module.GithubAccountStatusClient if platform == "github" else module.GrokWebStatusClient
    check = patch_reply(client, "check", module.WebCheck(status, **deepcopy(reply)))
    account = Account(platform, EMAIL, "", user_id="local-user", extra=dict(session_cookie="fixture-cookie", sso="fixture-sso"))
    if isinstance(expected, str):
        with pytest.raises(module.TemporaryUpstreamError) as error:
            PlatformRuntime().check_validity(account)
        assert str(error.value) == error.value.code == expected
    else:
        assert PlatformRuntime().check_validity(account) == expected
    check.assert_called_once_with({"user_session": "fixture-cookie"} if platform == "github" else "fixture-sso")


@pytest.mark.parametrize("reply,expected", [
    ({"summary": WINDSURF_STATE}, (True, WINDSURF_OVERVIEW)),
    ({"summary": {"valid": False, "account_overview": {"plan": "unknown"}}}, (False, {"plan": "unknown"})),
    (RuntimeError("Windsurf upstream unavailable"), (False, {})),
], ids=["valid", "invalid-with-overview", "upstream-error"])
def test_windsurf_validity(patch_reply, reply, expected):
    from platforms.windsurf.core import WindsurfClient

    check = patch_reply(WindsurfClient, "load_account_state", reply)
    assert PlatformRuntime().check_validity(Account("windsurf", EMAIL, "", extra=deepcopy(WINDSURF_AUTH))) == expected
    check.assert_called_once_with(session_token="old-session", account_id="old-account", org_id="old-org", fallback_email=EMAIL)


@pytest.mark.parametrize("reply,token,extra,valid", [
    ((True, KIRO_REFRESH), "", EXTRA["kiro"], True),
    ((False, {"error": "invalid_grant"}), "old-access", EXTRA["kiro"], False),
    (RuntimeError("Kiro upstream unavailable"), "old-access", EXTRA["kiro"], False),
    (None, "old-access", {}, True),
    (None, "", {}, False),
], ids=["refreshed", "refresh-rejected", "refresh-error", "access-only", "missing-credentials"])
def test_kiro_validity(kiro_core, patch_reply, reply, token, extra, valid):
    refresh = patch_reply(kiro_core, "refresh_kiro_token", reply)
    account = Account("kiro", EMAIL, "", token=token, extra=deepcopy(extra))
    assert PlatformRuntime().check_validity(account) == (valid, {})
    if reply is None:
        refresh.assert_not_called()
    else:
        refresh.assert_called_once_with("kiro-old-refresh", "kiro-client", "kiro-secret")


@pytest.mark.parametrize("reply,valid", [
    (SimpleNamespace(status_code=200), True),
    (SimpleNamespace(status_code=401), False),
    (OSError("Cursor upstream unavailable"), False),
], ids=["valid", "unauthorized", "upstream-error"])
def test_cursor_validity(patch_reply, reply, valid):
    get = patch_reply(curl_requests, "get", reply)
    assert PlatformRuntime().check_validity(Account("cursor", EMAIL, "", token="cursor-session")) == (valid, {})
    get.assert_called_once()
    assert get.call_args.args == ("https://cursor.com/api/auth/me",)
    assert get.call_args.kwargs["headers"]["Cookie"] == "WorkosCursorSessionToken=cursor-session"
