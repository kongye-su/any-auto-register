from __future__ import annotations

from datetime import datetime, timezone

from sqlmodel import Session, select

from db.database import ProviderDefinitionModel, ProviderSettingModel, engine


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class ProviderSettingsRepository:
    @staticmethod
    def with_field_defaults(
        definition: ProviderDefinitionModel | None,
        values: dict,
        *,
        category: str | None = None,
    ) -> dict:
        resolved = dict(values or {})
        for field in definition.get_fields() if definition else []:
            field_key = str(field.get("key") or "").strip()
            field_category = "auth" if field.get("category") == "auth" else "config"
            if not field_key or (category is not None and category != field_category):
                continue
            default_value = field.get("default_value")
            if resolved.get(field_key) in (None, "") and default_value not in (None, ""):
                resolved[field_key] = default_value
        return resolved

    @staticmethod
    def _select_by_type(provider_type: str):
        return (
            select(ProviderSettingModel, ProviderDefinitionModel)
            .join(ProviderDefinitionModel, ProviderDefinitionModel.id == ProviderSettingModel.definition_id)
            .where(ProviderDefinitionModel.provider_type == provider_type)
        )

    def list_by_type(self, provider_type: str):
        with Session(engine) as session:
            return session.exec(self._select_by_type(provider_type).order_by(ProviderSettingModel.definition_id)).all()

    def get_by_key(self, provider_type: str, provider_key: str) -> ProviderSettingModel | None:
        with Session(engine) as session:
            row = session.exec(
                self._select_by_type(provider_type).where(ProviderDefinitionModel.provider_key == provider_key)
            ).first()
            return row[0] if row else None

    def resolve_runtime_settings(self, provider_type: str, provider_key: str, overrides: dict | None = None) -> dict:
        with Session(engine) as session:
            row = session.exec(
                select(ProviderDefinitionModel, ProviderSettingModel)
                .outerjoin(ProviderSettingModel, ProviderSettingModel.definition_id == ProviderDefinitionModel.id)
                .where(ProviderDefinitionModel.provider_type == provider_type, ProviderDefinitionModel.provider_key == provider_key)
            ).first()
            if row is None:
                return dict(overrides or {})
            definition, item = row
            payload = {**item.get_config(), **item.get_auth()} if item else {}
            payload.update(overrides or {})
            return self.with_field_defaults(definition, payload)

    def list_enabled(self, provider_type: str):
        with Session(engine) as session:
            return session.exec(
                self._select_by_type(provider_type)
                .where(ProviderSettingModel.enabled.is_(True))
                .order_by(ProviderSettingModel.is_default.desc(), ProviderSettingModel.definition_id)
            ).all()

    def get_enabled_captcha_order(self) -> list[str]:
        return [
            definition.provider_key
            for _, definition in self.list_enabled("captcha")
            if definition.provider_key not in {"", "manual", "local_solver"}
        ]

    def get_default_provider_key(self, provider_type: str) -> str:
        items = self.list_enabled(provider_type)
        return items[0][1].provider_key if items else ""

    def delete(self, definition_id: int) -> bool:
        with Session(engine) as session:
            item = session.get(ProviderSettingModel, definition_id)
            if item is None:
                return False
            if item.is_default:
                definition = session.get(ProviderDefinitionModel, definition_id)
                row = session.exec(
                    self._select_by_type(definition.provider_type)
                    .where(ProviderSettingModel.definition_id != definition_id, ProviderSettingModel.enabled.is_(True))
                    .order_by(ProviderSettingModel.definition_id)
                ).first()
                if row:
                    replacement, _ = row
                    replacement.is_default = True
                    replacement.updated_at = _utcnow()
            session.delete(item)
            session.commit()
            return True

    def save(
        self,
        *,
        definition_id: int,
        display_name: str,
        enabled: bool,
        is_default: bool,
        config: dict,
        auth: dict,
    ) -> tuple[ProviderSettingModel, ProviderDefinitionModel]:
        with Session(engine, expire_on_commit=False) as session:
            definition = session.get(ProviderDefinitionModel, definition_id)
            if definition is None:
                raise ValueError("provider definition 不存在")
            item = session.get(ProviderSettingModel, definition_id)
            if item is None:
                item = ProviderSettingModel(definition_id=definition_id)

            if is_default:
                for other, _ in session.exec(
                    self._select_by_type(definition.provider_type)
                    .where(ProviderSettingModel.definition_id != definition_id, ProviderSettingModel.is_default.is_(True))
                ).all():
                    other.is_default = False
                    other.updated_at = _utcnow()

            config = dict(config)
            auth = dict(auth)
            for field in definition.get_fields():
                key = field.get("key")
                if field.get("category") == "auth" and key in config:
                    auth.setdefault(key, config.pop(key))

            item.display_name = display_name or definition.label or definition.provider_key
            item.enabled = enabled
            item.is_default = is_default
            item.set_config(self.with_field_defaults(definition, config, category="config"))
            item.set_auth(self.with_field_defaults(definition, auth, category="auth"))
            item.updated_at = _utcnow()
            session.add(item)
            session.commit()
            return item, definition
