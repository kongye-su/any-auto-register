from __future__ import annotations

from types import SimpleNamespace

from app.tasks.registration_followups import (
    GrokProtocolFollowupCollector,
    enqueue_grok_protocol_oauth,
    is_grok_protocol_registration,
)


class FakeRepository:
    def __init__(self, rows=()):
        self.rows = list(rows)

    def list_for_account_ids(self, account_ids):
        requested = set(account_ids)
        return [row for row in self.rows if row.account_id in requested]


class FakeTaskService:
    def __init__(self, *, error=None):
        self.calls = []
        self.error = error

    def create_oauth_task(self, account_ids, mode, **kwargs):
        self.calls.append((account_ids, mode, kwargs))
        if self.error:
            raise self.error
        return {"task_id": "oauth-task"}


def test_is_grok_protocol_registration_rejects_browser_accounts():
    protocol_account = SimpleNamespace(extra={"registration_mode": "protocol", "sso": "r", "sso_rw": "w"})
    browser_account = SimpleNamespace(extra={"sso": "r", "sso_rw": "w"})

    assert is_grok_protocol_registration("grok", {"executor_type": "protocol"}, protocol_account)
    assert not is_grok_protocol_registration("grok", {"executor_type": "headed"}, protocol_account)
    assert not is_grok_protocol_registration("grok", {"executor_type": "protocol"}, browser_account)
    assert not is_grok_protocol_registration("chatgpt", {"executor_type": "protocol"}, protocol_account)


def test_enqueue_filters_existing_oauth_and_active_tasks_then_creates_one_batch():
    repository = FakeRepository(
        [SimpleNamespace(account_id=2, access_token="access", refresh_token="refresh")]
    )
    service = FakeTaskService()

    result = enqueue_grok_protocol_oauth(
        [1, 1, 2, 3, 4],
        concurrency=5,
        use_proxy=True,
        repository=repository,
        active_account_ids_resolver=lambda: {3},
        task_service=service,
    )

    assert service.calls == [([1, 4], "authorize", {"concurrency": 4, "use_proxy": True})]
    assert result == {
        "created": True,
        "task_id": "oauth-task",
        "requested": 4,
        "queued": 2,
        "skipped_has_oauth": 1,
        "skipped_already_queued": 1,
    }


def test_enqueue_skips_task_creation_when_every_account_is_filtered():
    service = FakeTaskService()

    result = enqueue_grok_protocol_oauth(
        [1],
        concurrency=1,
        use_proxy=False,
        repository=FakeRepository(
            [SimpleNamespace(account_id=1, access_token="access", refresh_token="refresh")]
        ),
        active_account_ids_resolver=lambda: set(),
        task_service=service,
    )

    assert service.calls == []
    assert result["created"] is False
    assert result["queued"] == 0


def test_enqueue_returns_error_without_raising_when_task_creation_fails():
    result = enqueue_grok_protocol_oauth(
        [1],
        concurrency=1,
        use_proxy=False,
        repository=FakeRepository(),
        active_account_ids_resolver=lambda: set(),
        task_service=FakeTaskService(error=RuntimeError("queue unavailable")),
    )

    assert result["created"] is False
    assert result["error"] == "queue unavailable"


def test_collector_records_only_saved_grok_protocol_accounts_and_proxy_usage():
    collector = GrokProtocolFollowupCollector()
    protocol_account = SimpleNamespace(
        extra={"registration_mode": "protocol", "sso": "r", "sso_rw": "w"}
    )
    browser_account = SimpleNamespace(extra={"sso": "r", "sso_rw": "w"})

    collector.record(
        platform_name="grok",
        payload={"executor_type": "protocol"},
        account=protocol_account,
        account_id=5,
        resolved_proxy="http://proxy",
    )
    collector.record(
        platform_name="grok",
        payload={"executor_type": "headed"},
        account=browser_account,
        account_id=6,
        resolved_proxy="http://proxy",
    )

    assert collector.snapshot() == ([5], True)


def test_register_task_enqueues_one_oauth_followup_for_saved_protocol_account(monkeypatch):
    import app.tasks.registration_followups as followups
    from app.tasks.task_handlers import register

    account = SimpleNamespace(
        platform="grok",
        email="person@example.com",
        password="Password1!",
        extra={
            "registration_mode": "protocol",
            "sso": "read-cookie",
            "sso_rw": "write-cookie",
        },
    )
    followup_calls = []
    registration_events = []

    monkeypatch.setattr(register, "resolve_sms_provider", lambda _extra: (None, {}))
    shared_mailbox = object()
    monkeypatch.setattr(register, "default_mailbox_key", lambda: "default-mailbox")

    def create_mailbox(*, provider, extra, proxy):
        assert provider == "default-mailbox"
        return shared_mailbox

    def run_registration(_self, platform_name, *, executor_type, captcha_solver, proxy, extra,
                         email, password, mailbox, log_fn):
        assert platform_name == "grok"
        assert executor_type == "protocol"
        assert captcha_solver == "auto"
        assert proxy is email is password is None
        assert extra == {"identity_provider": "mailbox", "mail_provider": "default-mailbox"}
        assert mailbox is shared_mailbox
        assert log_fn == logger.log
        return account

    def save_registered_account(_self, saved_account):
        registration_events.append(("saved", saved_account))
        return 7

    monkeypatch.setattr(register, "create_mailbox", create_mailbox)
    monkeypatch.setattr(register.RegistrationRunner, "run", run_registration)
    monkeypatch.setattr(register.AccountsRepository, "save_registered_account", save_registered_account)
    monkeypatch.setattr(register.proxy_pool, "get_next", lambda: None)
    monkeypatch.setattr(register, "mark_outlook_mailbox_event", lambda *_args: None)
    monkeypatch.setattr(register.TaskLogsRepository, "append", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(
        register.PlatformRuntime, "on_registered",
        lambda _self, registered_account, _log: registration_events.append(("hook", registered_account)),
    )
    monkeypatch.setattr(register, "_auto_push_any2api", lambda *_args: None)
    monkeypatch.setattr(
        followups,
        "enqueue_grok_protocol_oauth",
        lambda ids, **kwargs: followup_calls.append((ids, kwargs))
        or {"created": True, "queued": len(ids)},
    )

    class FakeLogger:
        def is_cancel_requested(self):
            return False

        def log(self, *_args, **_kwargs):
            return None

        def set_progress(self, *_args, **_kwargs):
            return None

        def record_success(self):
            return None

        def record_error(self, *_args):
            return None

        def set_result_data(self, *_args, **_kwargs):
            return None

        def add_cashier_url(self, *_args):
            return None

        def finish(self, *_args, **_kwargs):
            return None

    logger = FakeLogger()
    register.execute_register_task(
        "grok",
        {
            "executor_type": "protocol",
            "count": 1,
            "concurrency": 1,
            "extra": {"identity_provider": "mailbox"},
        },
        logger,
    )

    assert registration_events == [("saved", account), ("hook", account)]
    assert followup_calls == [([7], {"concurrency": 1, "use_proxy": False})]
