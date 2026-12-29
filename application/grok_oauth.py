from __future__ import annotations

from datetime import datetime, timezone
from typing import Callable

from sqlmodel import Session, select

from core.datetime_utils import ensure_utc_datetime
from core.db import AccountModel, engine
from domain.accounts import AccountRecord
from infrastructure.account_oauth_repository import AccountOAuthRepository
from platforms.grok.protocol_mailbox import GrokProtocolOauthWorker


class GrokOAuthService:
    def __init__(
        self,
        *,
        repository: AccountOAuthRepository | None = None,
        worker_factory: Callable[
            [Callable[[str], None], str | None],
            GrokProtocolOauthWorker,
        ] | None = None,
        now_fn: Callable[[], datetime] | None = None,
    ):
        self.repository = repository or AccountOAuthRepository()
        self.worker_factory = worker_factory or (
            lambda log_fn, proxy: GrokProtocolOauthWorker(log_fn=log_fn, proxy=proxy)
        )
        self.now_fn = now_fn or (lambda: datetime.now(timezone.utc))

    @staticmethod
    def _credential_values(account: AccountRecord) -> dict[str, str]:
        credential_data = account.credentials or {}
        if isinstance(credential_data, list):
            credential_data = {item.get("key"): item.get("value") for item in credential_data if isinstance(item, dict)}
        values = {str(key): str(value or "").strip() for key, value in dict(credential_data.get("data") or credential_data).items()}
        values.update({str(key): str(value or "").strip() for key, value in account.extra.items() if key in {"sso", "sso_rw"}})
        return values

    @staticmethod
    def _token_datetime(value: object, field_name: str) -> datetime:
        parsed = ensure_utc_datetime(value if isinstance(value, (datetime, str)) else None)
        if parsed is None:
            raise RuntimeError(f"Grok OAuth response has invalid {field_name}")
        return parsed

    def _save_tokens(self, account: AccountRecord, token_data: dict) -> None:
        expires_at = self._token_datetime(token_data.get("expired"), "expired")
        last_refresh_at = ensure_utc_datetime(token_data.get("last_refresh"))
        if last_refresh_at is None:
            last_refresh_at = ensure_utc_datetime(self.now_fn())
        self.repository.save(
            account_id=account.id,
            access_token=str(token_data.get("access_token") or "").strip(),
            refresh_token=str(token_data.get("refresh_token") or "").strip(),
            expires_at=expires_at,
            last_refresh_at=last_refresh_at,
        )

    def _authorize(
        self,
        account: AccountRecord,
        worker: GrokProtocolOauthWorker,
    ) -> dict[str, str]:
        credentials = self._credential_values(account)
        missing = [name for name in ("sso", "sso_rw") if not credentials.get(name)]
        if missing:
            raise ValueError(f"Grok OAuth missing account credentials: {', '.join(missing)}")
        token_data = worker.run_with_cookies(
            sso=credentials["sso"],
            sso_rw=credentials["sso_rw"],
        )
        self._save_tokens(account, token_data)
        return {"action": "authorized"}

    def process_account(
        self,
        account: AccountRecord,
        *,
        mode: str,
        log_fn: Callable[[str], None] = print,
        proxy: str | None = None,
        proxy_resolver: Callable[[], str | None] | None = None,
    ) -> dict[str, str]:
        if account.platform != "grok":
            raise ValueError("OAuth operation only supports Grok accounts")
        if mode not in {"authorize", "refresh"}:
            raise ValueError(f"Unsupported Grok OAuth mode: {mode}")

        stored = self.repository.get(account.id)
        has_tokens = bool(
            stored
            and str(stored.access_token or "").strip()
            and str(stored.refresh_token or "").strip()
        )

        def _create_worker() -> GrokProtocolOauthWorker:
            resolved_proxy = proxy_resolver() if proxy_resolver else proxy
            if proxy_resolver and not resolved_proxy:
                raise RuntimeError("OAuth 已启用代理，但代理池中没有可用代理")
            return self.worker_factory(log_fn, resolved_proxy)

        if not has_tokens:
            return self._authorize(account, _create_worker())
        if mode == "authorize":
            return {"action": "skipped"}

        expires_at = ensure_utc_datetime(stored.expires_at)
        now = ensure_utc_datetime(self.now_fn()) or datetime.now(timezone.utc)
        if expires_at is not None and expires_at > now:
            return {"action": "skipped"}

        token_data = _create_worker().refresh_with_token(
            str(stored.refresh_token)
        )
        self._save_tokens(account, token_data)
        return {"action": "refreshed"}


def _create_persistent_task(
    account_ids: list[int],
    mode: str,
    concurrency: int,
    use_proxy: bool,
) -> dict:
    from application.tasks import create_oauth_task

    return create_oauth_task(
        "grok",
        account_ids,
        mode,
        concurrency=concurrency,
        use_proxy=use_proxy,
    )


def _wake_task_runtime() -> None:
    from services.task_runtime import task_runtime

    task_runtime.wake_up()


class GrokOAuthTaskService:
    def __init__(
        self,
        *,
        task_creator: Callable[[list[int], str, int, bool], dict] | None = None,
        wake_up: Callable[[], None] | None = None,
    ):
        self.task_creator = task_creator or _create_persistent_task
        self.wake_up = wake_up or _wake_task_runtime

    @staticmethod
    def _resolve_account_ids(account_ids: list[int]) -> list[int]:
        requested = list(dict.fromkeys(int(value) for value in account_ids if int(value) > 0))
        with Session(engine) as session:
            if not requested:
                return [
                    int(value)
                    for value in session.exec(
                        select(AccountModel.id)
                        .where(AccountModel.platform == "grok")
                        .order_by(AccountModel.id)
                    ).all()
                ]

            found_ids = [
                int(value)
                for value in session.exec(
                    select(AccountModel.id)
                    .where(AccountModel.platform == "grok")
                    .where(AccountModel.id.in_(requested))
                    .order_by(AccountModel.id)
                ).all()
            ]
        return found_ids

    def create_oauth_task(
        self,
        account_ids: list[int],
        mode: str,
        *,
        concurrency: int = 1,
        use_proxy: bool = False,
    ) -> dict:
        if mode not in {"authorize", "refresh"}:
            raise ValueError(f"Unsupported Grok OAuth mode: {mode}")
        resolved_ids = self._resolve_account_ids(account_ids)
        normalized_concurrency = min(max(int(concurrency or 1), 1), 5)
        task = self.task_creator(
            resolved_ids,
            mode,
            normalized_concurrency,
            bool(use_proxy),
        )
        self.wake_up()
        return task
