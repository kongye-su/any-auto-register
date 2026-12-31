# Tasks

## 1. 拆分 SMS 基类契约 (`providers/sms/base.py`)

- [x] 1.1 在 `providers/sms/base.py` 收敛 `BaseSmsProvider`（移除设置页目录/查价属性与方法，不改动现有 3 个抽象方法），并新增继承自 `BaseSmsProvider` 的 `ManagedSmsProvider`（声明 `api_key`、`default_service`、`default_country` 及 `get_balance`/`get_countries`/`get_services`/`get_prices`/`get_top_countries`/`get_best_country`），在 `tests/test_sms_provider.py` 中补充两层基类约束单测并验证通过（`pytest tests/test_sms_provider.py -v`）

## 2. 迁移 3 个 SMS 驱动与上层 `SmsService`

- [x] 2.1 更新 `providers/sms/herosms.py` 改为继承 `ManagedSmsProvider`（`SmsBowerProvider` 自动继承，核验 `SmsActivateProvider` 仅继承 `BaseSmsProvider`），验证 `pytest tests/test_sms_provider.py tests/test_herosms_api.py tests/test_registration_phone_callbacks.py -v` 通过
- [x] 2.2 更新 `app/providers/sms.py` 面向 `ManagedSmsProvider` 编程并校验 `isinstance(provider, ManagedSmsProvider)`，补充非 `ManagedSmsProvider` 拦截单测并验证 `pytest tests/test_sms_provider.py tests/test_architecture_layers.py -v` 通过

## 3. 清理空泛动态代理驱动 (`providers/proxy/`)

- [x] 3.1 删除 `providers/proxy/api_extract.py` 与 `providers/proxy/rotating_gateway.py`，从 `db/provider_definitions_repository.py` 移除对应 2 条内置定义（保留 `providers/proxy/base.py`、代理服务工厂、代理池与前端入口不动）
- [x] 3.2 更新 `tests/test_proxy_providers.py`（移除两个已删驱动的用例，改用测试替身验证 `create_proxy_provider` / `get_dynamic_proxy` 与静态回退）、`tests/test_account_refactor_contract.py` 与 `tests/test_provider_field_defaults.py`，验证 `pytest tests/test_proxy_providers.py tests/test_account_refactor_contract.py tests/test_provider_field_defaults.py tests/test_architecture_layers.py -v` 通过

## 4. 精炼 Mailbox 域契约与边界 (`providers/mailbox/`, `app/providers/`, `api/`)

- [x] 4.1 在 `providers/mailbox/base.py` 的 `BaseMailbox` 新增 `supports_fallback: bool = True`，在 `providers/mailbox/laoudo.py` 的 `LaoudoMailbox` 覆写 `supports_fallback = False`，更新 `app/providers/provider_factory.py` 的 `create_mailbox()` 改为读取 `get_provider_class("mailbox", item.driver_type)` 的 `supports_fallback` 过滤候选列表，补充单测验证 `LaoudoMailbox` 默认不进入 fallback 且工厂无驱动名硬编码（`pytest tests/test_outlook_email_mailbox.py tests/test_architecture_layers.py -v`）
- [x] 4.2 在 `providers/mailbox/instant_mail.py` 新增 `list_domain_options()` 复用 `DEFAULTS` 与动态拉取逻辑，在 `app/providers/provider_settings.py` 通过 `providers.get_provider_class("mailbox", "instant_mail_api")` 暴露 `list_instant_mail_domains()`，精简 `api/provider_settings.py` 的 `/instant-mail-domains` 路由删除重复域名表与 `requests.get`，更新并验证 `pytest tests/test_instant_mail_mailbox.py tests/test_architecture_layers.py -v` 通过
- [x] 4.3 在 `providers/mailbox/base.py` 的 `BaseMailbox` 中提供 `wait_for_code()` 与 `wait_for_link()` 默认轮询实现（基于 `_fetch_messages` / `_iter_new_messages` 钩子），迁移各邮箱驱动复用基类轮询并统一默认 `keyword=""` 与验证码正则，补充基类轮询单测并验证 `pytest tests/test_ddg_email_cfworker.py tests/test_instant_mail_mailbox.py tests/test_outlook_email_mailbox.py -v` 通过
- [x] 4.4 在 `providers/mailbox/base.py` 的 `BaseMailbox` 新增 `on_registration_event(account, event) -> list[str]`（并在 `FallbackMailbox` 内部委托），在 `providers/mailbox/outlook_email.py` 实现该钩子，简化 `app/providers/provider_factory.py` 的 `mark_outlook_mailbox_event()` 移除 `_resolve_mailbox` 私有反射与 `hasattr`，同步更新并验证 `pytest tests/test_outlook_email_mailbox.py tests/test_grok_registration_followups.py -v` 通过
