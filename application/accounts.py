from __future__ import annotations

from core.datetime_utils import serialize_datetime
from domain.accounts import AccountCreateCommand, AccountDeleteCommand, AccountImportLine, AccountQuery, AccountRecord, AccountStats, AccountUpdateCommand
from infrastructure.accounts_repository import AccountsRepository


class AccountsService:
    def __init__(self, repository: AccountsRepository | None = None):
        self.repository = repository or AccountsRepository()

    def list_accounts(self, query: AccountQuery) -> dict:
        total, items = self.repository.list(query)
        return {"total": total, "page": query.page, "items": [self._summary(item) for item in items]}

    def get_account(self, account_id: int) -> dict | None:
        item = self.repository.get(account_id)
        return self._detail(item) if item else None

    def create_account(self, command: AccountCreateCommand) -> dict:
        return self._detail(self.repository.create(command))

    def update_account(self, account_id: int, command: AccountUpdateCommand) -> dict | None:
        item = self.repository.update(account_id, command)
        return self._detail(item) if item else None

    def delete_accounts(self, command: AccountDeleteCommand) -> dict:
        if not command.platform.strip():
            raise ValueError("platform is required")
        ids = list(dict.fromkeys(int(value) for value in command.ids if int(value) > 0))
        deleted = self.repository.delete(command.platform, ids)
        return {"ok": True, "deleted": deleted, "requested": len(ids) if ids else deleted}

    def import_accounts(self, platform: str, lines: list[str]) -> dict:
        parsed = []
        for line in lines:
            parts = line.strip().split(maxsplit=1)
            if len(parts) == 2:
                parsed.append(AccountImportLine(parts[0], parts[1]))
        return {"created": self.repository.import_lines(platform, parsed)}

    def export_csv(self, query: AccountQuery) -> str:
        return self.repository.export_csv(query)

    def get_stats(self) -> dict:
        stats: AccountStats = self.repository.stats()
        return {"total": stats.total, "by_platform": stats.by_platform, "by_account_type": stats.by_account_type,
                "by_account_status": stats.by_account_status, "by_subscription_status": stats.by_subscription_status,
                "by_subscription_plan": stats.by_subscription_plan, "by_credential_status": stats.by_credential_status,
                "by_oauth_status": stats.by_oauth_status}

    @staticmethod
    def _summary(item: AccountRecord) -> dict:
        return {"id": item.id, "platform": item.platform, "email": item.email, "password": item.password,
                "account_type": item.account_type, "extra": item.extra, "state": item.state, "subscription": item.subscription,
                "credentials": item.credentials, "oauth": item.oauth, "provider_resources": item.provider_resources,
                "display_summary": item.display_summary,
                "created_at": serialize_datetime(item.created_at)}

    @staticmethod
    def _detail(item: AccountRecord) -> dict:
        return {"id": item.id, "platform": item.platform, "email": item.email, "password": item.password,
                "account_type": item.account_type, "extra": item.extra, "state": item.state,
                "subscription": item.subscription, "credentials": item.credentials, "oauth": item.oauth,
                "provider_resources": item.provider_resources, "display_summary": item.display_summary,
                "created_at": serialize_datetime(item.created_at)}
