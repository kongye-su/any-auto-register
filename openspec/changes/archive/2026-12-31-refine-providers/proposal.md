# Proposal

## Why

在完成 `providers/` 与外层的边界收口（零本地依赖、统一 `providers/__init__.py` 导入自发现、仅 `app/providers/` 直接调用）后，在 `provider-refinement` 分支上集中精炼 `providers/` 内部 `sms`、`proxy`、`mailbox` 三个已评审子域的基类契约与驱动实现：

1. **SMS 域**：`providers/sms/base.py` 将「核心接码服务」与「设置页余额/国家/服务/价格查询」混在同一个 `BaseSmsProvider` 上，基础驱动被迫背负大量 `NotImplementedError` 查询方法，上层 `app/providers/sms.py` 也无法从类型上区分是否支持状态展示。
2. **Proxy 域**：`providers/proxy/api_extract.py` 与 `rotating_gateway.py` 过于空泛、未对接具体服务商且实际不用，应删除驱动文件但保留动态代理扩展框架。
3. **Mailbox 域**：工厂硬编码排除 `laoudo_api` 参与 fallback、`api/provider_settings.py` 重复实现了 `InstantMailMailbox` 的域名拉取、各邮箱驱动重复复制了两遍 `wait_for_code` / `wait_for_link` 轮询循环且默认参数漂移，以及 Outlook 自动打标需反射穿透 `FallbackMailbox._resolve_mailbox`。

## What Changes

### SMS 域（`providers/sms/`）
- **BREAKING** 拆分 `providers/sms/base.py` 中的 SMS 基类为两层：
  - **`BaseSmsProvider(ABC)`**（基础接码层）：仅保留核心接码抽象方法（`get_number`、`get_code`、`cancel`）与可选的验证/复用生命周期钩子（`report_success`、`verification_session`、`rent_for_verification`、`set_resend_callback`、`mark_code_failed`、`mark_send_failed`、`mark_send_succeeded`、`get_reuse_info`），移除设置页目录/余额/查价属性与方法。
  - **`ManagedSmsProvider(BaseSmsProvider)`**（可管理/状态展示层）：继承 `BaseSmsProvider`，声明设置页状态与表单查询契约（`api_key`、`default_service`、`default_country` 与 `get_balance`、`get_countries`、`get_services`、`get_prices`、`get_top_countries`、`get_best_country`）。
- 调整现有 3 个 SMS 驱动的继承归属：
  - `SmsActivateProvider`（`providers/sms/sms_activate.py`）保持继承 `BaseSmsProvider`；
  - `HeroSmsProvider`（`providers/sms/herosms.py`）与 `SmsBowerProvider`（`providers/sms/smsbower.py`）改为继承 `ManagedSmsProvider`。
- 更新 `app/providers/sms.py`：`SmsService` 面向 `ManagedSmsProvider` 编程并校验实例类型，拦截不支持状态查询的基础驱动。

### Proxy 域（清理两个空泛驱动文件）
- **BREAKING** 删除 `providers/proxy/api_extract.py` 与 `providers/proxy/rotating_gateway.py` 两个未对接具体服务商的驱动文件，并从 `db/provider_definitions_repository.py` 移除对应两条内置定义。
- **保留动态代理服务框架**（`providers/proxy/base.py`、`providers/__init__.py` 的 `proxy` 分类、`provider_factory.py` / `proxy_pool.py` / `provider_settings.py` / `/api/config/options` 及前端设置页「代理服务」区块），便于后续接入具体代理供应商。

### Mailbox 域（`providers/mailbox/`）
- 在 `BaseMailbox` 新增类属性 `supports_fallback: bool = True`，`LaoudoMailbox` 覆写为 `supports_fallback = False`；`app/providers/provider_factory.py` 的 `create_mailbox()` 改为按驱动类属性过滤 fallback 候选，消除 `item.driver_type != "laoudo_api"` 硬编码。
- 在 `providers/mailbox/instant_mail.py` 复用其 `DEFAULTS` 与 `get_domains()` 提供统一域名选项方法；`app/providers/provider_settings.py` 通过 `providers.get_provider_class` 转发，`api/provider_settings.py` 删除 40 行重复的硬编码域名表与 `requests.get` 上游请求。
- 在 `BaseMailbox` 中提供 `wait_for_code()` 与 `wait_for_link()` 的默认轮询实现（统一超时循环、旧邮件 ID 过滤、默认 `keyword=""` 与 6 位验证码提取正则），各具体邮箱驱动改为仅提供消息拉取钩子（`_fetch_messages` / `_iter_new_messages`），消除十余个驱动里重复复制的轮询样板代码与行为漂移。
- 在 `BaseMailbox` 新增默认空钩子 `on_registration_event(account, event) -> list[str]`，由 `FallbackMailbox` 内部委托并由 `OutlookEmailMailbox` 覆写实现打标，消除 `app/providers/provider_factory.py` 中对私有 `_resolve_mailbox` 的反射穿透与 `hasattr(mark_registration_success)` 判断。

## Capabilities

### New Capabilities

- `sms-provider-tiers`: 两层 SMS 供给契约（基础接码 `BaseSmsProvider` 与设置页状态管理 `ManagedSmsProvider`），明确各自必需接口与上层 `SmsService` 的类型边界。
- `proxy-provider-removal`: 移除内置的两个空泛动态代理驱动（`api_extract`、`rotating_gateway`），同时保留 `BaseProxyProvider` 与代理服务扩展框架供后续接入具体供应商。
- `mailbox-provider-refinement`: 用驱动声明式属性 `supports_fallback` 消除工厂对 `laoudo_api` 的硬编码特判，收口 Instant Mail 域名列表拉取至驱动与服务层，在 `BaseMailbox` 提供 `wait_for_code` / `wait_for_link` 默认轮询，并引入 `on_registration_event` 钩子消除打标反射穿透。

### Modified Capabilities

<!-- 项目当前尚无既有 openspec/specs/ 基线，本次 3 项能力均为首次建档。 -->

## Impact

- 受影响范围：
  - SMS 域：`providers/sms/base.py`、`providers/sms/herosms.py`、`providers/sms/smsbower.py`、`providers/sms/sms_activate.py`、`app/providers/sms.py`、`tests/test_sms_provider.py`
  - Proxy 域：删除 `providers/proxy/api_extract.py`、`providers/proxy/rotating_gateway.py`；更新 `db/provider_definitions_repository.py` 及 `tests/{test_proxy_providers,test_account_refactor_contract,test_provider_field_defaults}.py`（不动前端、`providers/proxy/base.py`、`proxy_pool.py`、`provider_factory.py`、`config.py`）
  - Mailbox 域：`providers/mailbox/base.py` 与各邮箱驱动（消除重复 `wait_for_code`/`wait_for_link` 轮询，补 `supports_fallback`、`on_registration_event` 与 `InstantMailMailbox.list_domain_options`）、`app/providers/{provider_factory,provider_settings}.py`、`api/provider_settings.py`、`tests/test_*mailbox*.py`、`tests/test_grok_registration_followups.py`
