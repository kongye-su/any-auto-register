from contextlib import contextmanager
from unittest.mock import Mock, call

import pytest
from sqlmodel import Session

from app.platforms.account_overview import build_account_overview
from app.platforms.platform_env import PlatformEnv
from app.platforms.platform_runtime import PlatformRuntime
from core.schemas import Account, ActionExecutionResult
from db.database import AccountCredentialModel, AccountModel, AccountOAuthCredentialModel, AccountSubscriptionModel, engine
from platforms.base import BasePlatform
from platforms.operations import ActionResult, ActionSpec, CheckResult


@pytest.mark.parametrize("fail", [False, True])
def test_executor_is_lazy_reused_and_closed(fail):
    events = []
    executor = object()

    @contextmanager
    def open_executor(executor_type, *, proxy):
        events.append((executor_type, proxy))
        try:
            yield executor
        finally:
            events.append("closed")

    options = dict(executor_factory=open_executor, executor_type="headless", proxy="http://proxy.test:8080")
    with PlatformEnv(**options):
        assert events == []
    assert events == []

    def run():
        with PlatformEnv(**options) as env:
            assert env.get_executor() is env.get_executor() is executor
            assert events == [("headless", "http://proxy.test:8080")]
            if fail:
                raise ValueError("worker failed")

    if fail:
        with pytest.raises(ValueError, match="worker failed"):
            run()
    else:
        run()
    assert events == [("headless", "http://proxy.test:8080"), "closed"]


def test_turnstile_loads_candidates_in_order_and_stops_on_success():
    unavailable, empty, ready = (Mock() for _ in range(3))
    unavailable.ensure_ready.side_effect = RuntimeError("unavailable")
    empty.solve_turnstile.return_value = " "
    ready.solve_turnstile.return_value = " token "
    factory = Mock(side_effect=[unavailable, empty, ready])
    log = Mock()

    with PlatformEnv(
        captcha_factory=factory, captcha_configured=lambda key, extra: True,
        captcha_keys=lambda: [" First ", "manual", "FIRST"],
        protocol_captcha_order=("second", "third", "never"), log_fn=log,
    ) as env:
        factory.assert_not_called()
        assert env.solve_turnstile("https://example.test", "site-key") == "token"

    assert factory.call_args_list == [call(key, {}) for key in ("first", "second", "third")]
    unavailable.solve_turnstile.assert_not_called()
    ready.solve_turnstile.assert_called_once_with("https://example.test", "site-key")
    assert log.call_args_list == [
        call("尝试 Turnstile provider: first"),
        call("Turnstile provider 失败: first -> unavailable"),
        call("尝试 Turnstile provider: second"),
        call("Turnstile provider 失败: second -> 未返回有效 token"),
        call("尝试 Turnstile provider: third"),
    ]


def test_injected_config_can_be_updated():
    settings = {}
    env = PlatformEnv(config_getter=settings.get, config_setter=settings.__setitem__, config_all=lambda: settings)
    assert env.get_config("setting", "fallback") == "fallback"
    env.set_config("setting", "updated")
    assert env.get_config("setting") == "updated"
    snapshot = env.get_config_all()
    assert snapshot == settings and snapshot is not settings


def test_account_overview_keeps_common_fields_and_chip_order():
    data = {
        "valid": False, "remote_user": {"email": "remote@example.test"}, "trial_eligible": True,
        "trial_length_days": 7, "has_valid_payment_method": False, "remaining_credits": 0,
        "usage_breakdowns": [None, {"resource_type": "credits", "remaining_usage": 0, "usage_limit": 5}],
        "quota_note": "example note",
    }
    overview = build_account_overview("fixture", data)
    assert overview.pop("checked_at").endswith("Z")
    assert overview == {
        "platform": "fixture", "valid": False, "actual_email": "remote@example.test", "trial_eligible": True,
        "trial_length_days": 7, "has_valid_payment_method": False, "remaining_credits": 0,
        "usage_breakdowns": data["usage_breakdowns"], "quota_note": "example note",
        "chips": ["失效", "可试用", "7天试用", "未绑卡", "credits 剩0 / 5"],
    }
    empty_overview = build_account_overview("fixture", {})
    assert empty_overview.pop("checked_at").endswith("Z")
    assert empty_overview == {"platform": "fixture", "chips": []}


@pytest.fixture
def action_account(monkeypatch):
    class Platform(BasePlatform):
        name = "fixture"

        def check_valid(self, account, env):
            return CheckResult(True)

        def _result(self, account, params, env):
            assert not vars(self)
            assert env.proxy == "http://proxy.test:8080"
            assert env.extra == {"test": True}
            return params["result"]

        actions = (ActionSpec("action", "Action", _result, sync=True, aliases=("alias",)),)

    monkeypatch.setattr("app.platforms.platform_runtime.get", lambda _: Platform)
    with Session(engine) as session:
        account = AccountModel(platform="fixture", email="account@example.test", password="password")
        session.add(account)
        session.commit()
        return account.id


def run_action(account_id, result, action_id="alias"):
    return PlatformRuntime().execute_action(
        "fixture", account_id, action_id, {"result": result}, proxy="http://proxy.test:8080", extra={"test": True},
    )


def test_action_persists_only_declared_updates_and_preserves_existing_fields(action_account):
    with Session(engine) as session:
        credentials = AccountCredentialModel(account_id=action_account)
        credentials.set_data({"existing": "credential"})
        oauth = AccountOAuthCredentialModel(account_id=action_account, refresh_token="existing-refresh")
        oauth.set_extra({"existing": "oauth"})
        subscription = AccountSubscriptionModel(account_id=action_account, subscription_status="trial")
        subscription.set_usage({"remaining_credits": 5})
        session.add_all([credentials, oauth, subscription])
        session.commit()

    data = {"api_key": "response-key", "access_token": "response-access", "refresh_token": "response-refresh"}
    result = ActionResult(
        ok=True, data=data, credentials={"api_key": "saved-key"},
        oauth_tokens={"access_token": "saved-access", "client_id": "saved-client"},
        plan="plus", overview={"plan": "ignored-plan", "valid": True},
    )
    assert run_action(action_account, result) == ActionExecutionResult(ok=True, data=data)
    assert result.oauth_tokens == {"access_token": "saved-access", "client_id": "saved-client"}
    assert [item.id for item in PlatformRuntime().list_actions("fixture")] == ["action"]
    assert PlatformRuntime().list_capabilities("fixture") == ["action"]
    with Session(engine) as session:
        account = session.get(AccountModel, action_account)
        credentials = session.get(AccountCredentialModel, action_account)
        oauth = session.get(AccountOAuthCredentialModel, action_account)
        subscription = session.get(AccountSubscriptionModel, action_account)
        assert account.account_type == "with_credentials"
        assert credentials.get_data() == {"existing": "credential", "api_key": "saved-key"}
        assert (oauth.access_token, oauth.refresh_token) == ("saved-access", "existing-refresh")
        assert oauth.get_extra() == {"existing": "oauth", "client_id": "saved-client"}
        assert (subscription.subscription_status, subscription.subscription_plan) == ("trial", "plus")
        assert subscription.get_usage() == {"remaining_credits": 5}


def test_action_overview_can_supply_plan(action_account):
    assert run_action(action_account, ActionResult(ok=True, overview={"plan": "plus"}), "action").ok
    with Session(engine) as session:
        subscription = session.get(AccountSubscriptionModel, action_account)
        assert (subscription.subscription_status, subscription.subscription_plan) == ("free", "plus")


@pytest.mark.parametrize("ok", [True, False])
def test_undeclared_response_or_failed_action_does_not_write(action_account, ok):
    data = {"api_key": "key", "access_token": "token", "plan": "pro", "valid": True}
    declared = {} if ok else {"credentials": {"api_key": "key"}, "plan": "pro", "overview": {"valid": True}}
    result = ActionResult(ok=ok, data=data, **declared)
    assert run_action(action_account, result) == ActionExecutionResult(ok=ok, data=data)
    with Session(engine) as session:
        assert session.get(AccountModel, action_account).account_type != "with_credentials"
        assert session.get(AccountCredentialModel, action_account) is None
        assert session.get(AccountOAuthCredentialModel, action_account) is None
        assert session.get(AccountSubscriptionModel, action_account) is None


def test_unknown_action_uses_not_supported_result(action_account):
    assert run_action(action_account, None, "unknown") == ActionExecutionResult(
        ok=False, data={"error_type": "not_supported"}, error="Platform fixture does not support action: unknown",
    )


@pytest.mark.parametrize("executor_type, action_id, params", [
    ("protocol", "payment_link", {}),
    ("headed", "payment_link_browser", {"timeout": 240, "headless": "false", "payment_channel": "checkout"}),
])
def test_windsurf_followup_uses_saved_account_and_merges_data(monkeypatch, executor_type, action_id, params):
    from app.tasks.task_handlers import register

    data = {"cashier_url": "https://checkout.example.test", "session_token": "updated"}
    execute = Mock(return_value=ActionExecutionResult(ok=True, data=data))
    save = Mock()
    monkeypatch.setattr(PlatformRuntime, "execute_action", execute)
    monkeypatch.setattr(register.AccountsRepository, "save_registered_account", save)
    account = Account("windsurf", "user@example.test", "password", extra={"original": "value"})
    logger = Mock()
    options = {"executor_type": executor_type, "captcha_solver": "auto", "proxy": "http://proxy.test", "extra": {}}

    register._auto_followup_windsurf_payment(
        platform_name="windsurf", account_id=42, account=account, payload={"executor_type": executor_type},
        registration_options=options, logger=logger,
    )

    execute.assert_called_once_with("windsurf", 42, action_id, params, log_fn=logger.log, **options)
    save.assert_called_once_with(account)
    assert account.extra == {"original": "value", **data}
    logger.add_cashier_url.assert_called_once_with(data["cashier_url"])
