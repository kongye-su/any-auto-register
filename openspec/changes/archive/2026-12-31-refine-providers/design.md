# Design

## Context

详见 [proposal.md](./proposal.md)。本变更用于统筹 `provider-refinement` 分支下 `providers/` 5 大供给域的内部实现精炼，采用**逐域评审、逐域补充**的节奏。

当前已完成审阅并定稿的域为 **SMS 域（`providers/sms/`）**、**Proxy 域（`providers/proxy/`）** 与 **Mailbox 域（`providers/mailbox/`）**：
- **SMS 域**：`providers/sms/base.py` 混杂了基础接码、HeroSMS 复用钩子和 6 个设置页查询方法；`sms_activate.py` 仅提供基础接码；`herosms.py` 与 `smsbower.py` 同时支撑设置页查询。
- **Proxy 域**：`providers/proxy/` 下的 `api_extract.py` 与 `rotating_gateway.py` 未对接具体服务商且实际不用，需直接删除；但 `BaseProxyProvider`、动态代理工厂/探活与设置页「代理服务」框架予以保留，方便后续接入具体代理商。
- **Mailbox 域**：`provider_factory.py` 硬编码排除了 `laoudo_api` 参与自动降级；`api/provider_settings.py` 重复实现了 `InstantMailMailbox` 已有的域名清单与 `temp-mail.io` 动态拉取逻辑；十余个邮箱驱动各自复制粘贴了两遍 `wait_for_code` / `wait_for_link` 轮询循环且默认参数出现漂移（如 `aitre`/`laoudo` 默认 `keyword="trae"`）。`tempmail_web` 的浏览器资源优化单列至独立变更 `optimize-tempmail-web`。

## Goals / Non-Goals

**Goals:**
- 按域逐步精简与规范 `providers/` 内部基类契约与驱动实现。
- SMS 域：将 `BaseSmsProvider` 收敛为纯基础接码契约，新增 `ManagedSmsProvider(BaseSmsProvider)` 承载设置页状态与目录查询契约，供 `HeroSmsProvider` / `SmsBowerProvider` 继承并供 `app/providers/sms.py` 消费。
- Proxy 域：仅删除 `providers/proxy/api_extract.py`、`providers/proxy/rotating_gateway.py` 及对应 2 条内置种子定义，保持 `BaseProxyProvider` 与动态代理服务扩展框架不动。
- Mailbox 域：引入 `BaseMailbox.supports_fallback` 消除工厂硬编码特判，收口 `InstantMailMailbox` 域名选项到驱动 + 服务层，在 `BaseMailbox` 统一 `wait_for_code` / `wait_for_link` 默认轮询行为，并新增 `on_registration_event` 钩子消除打标反射穿透。

**Non-Goals:**
- 不为尚未评审的子域（`captcha`、`vision`）预先设计未确认的大改方案。
- 不在本变更内改造 `tempmail_web.py`（已拆出至独立变更 `optimize-tempmail-web`），也不在本变更内移除 `local_ms_pool`（由既有变更 `remove-local-ms-pool` 负责）。
- 保留动态代理服务框架（`providers/proxy/base.py`、`providers/__init__.py` 的 `proxy` 槽位、`provider_factory.py`、`proxy_pool.py`、`provider_settings.py`、`app/system/config.py` 与前端设置页「代理服务」区块）及静态代理池。
- 不修改数据库 `provider_definitions` / `provider_settings` 表结构。
- SMS 域当前暂不拆分 `herosms.py`（906 行）内部实现、不迁移 `PhoneCallbackController` 的文件位置（后续如确认需要再按 `openspec-update-change` 追加）。

## Decisions

### Decision 1 (SMS): 两层类继承 `BaseSmsProvider` → `ManagedSmsProvider`
- **方案**：
  - `BaseSmsProvider(ABC)`：保留 3 个 `@abstractmethod`（`get_number`、`get_code`、`cancel`）与现有可选生命周期/复用钩子（`report_success`、`set_resend_callback`、`mark_code_failed`、`mark_send_failed`、`mark_send_succeeded`、`get_reuse_info`、`verification_session`、`rent_for_verification`、`auto_report_success_on_code`），不在基类额外强制声明 `from_config`。
  - `ManagedSmsProvider(BaseSmsProvider)`：声明设置页状态所需的 `api_key: str = ""`、`default_service: str = ""`、`default_country: str = ""` 以及查询方法 `get_balance`、`get_countries`、`get_services`、`get_prices`（`@abstractmethod`）与 `get_top_countries`、`get_best_country`（默认 `NotImplementedError`）。
- **备选方案（放弃）**：用独立 Mixin 或 `app/providers/sms.py` 局部 `Protocol`。放弃原因：两层继承在 `providers/sms/base.py` 里能直观区分“基础接码 vs 可展示状态接码”，且支持 `isinstance(provider, ManagedSmsProvider)` 显式校验。

### Decision 2 (SMS): `app/providers/sms.py` 面向 `ManagedSmsProvider` 校验
- **方案**：`app/providers/sms.py` 的 `create_provider()` 返回类型改为 `ManagedSmsProvider`，并在创建后校验 `isinstance(provider, ManagedSmsProvider)`，不满足时抛出明确的 `TypeError` / `ValueError`。

### Decision 3 (Proxy): 仅删两个空泛驱动，保留代理服务扩展框架
- **方案**：删除 `providers/proxy/api_extract.py`、`providers/proxy/rotating_gateway.py` 及 `db/provider_definitions_repository.py` 中对应的 2 条内置定义；保留 `providers/proxy/base.py` 不动；同步收敛 `tests/test_proxy_providers.py`（改用临时测试驱动验证 `create_proxy_provider` / `get_dynamic_proxy` 扩展机制仍可用）并清理另两处单测里对 `api_extract` / `rotating_gateway` 的断言。
- **备选方案（放弃）**：连同整个 `providers/proxy/` 框架、`/api/config/options` 和前端设置页一起删掉。放弃原因：改动面过大，且后续接入具体代理供应商时还得重新搭一遍。

### Decision 4 (Mailbox): 用驱动类属性 `supports_fallback` 取代工厂硬编码
- **方案**：在 `BaseMailbox` 定义 `supports_fallback: bool = True`，在 `LaoudoMailbox` 覆写 `supports_fallback = False`。`app/providers/provider_factory.py` 的 `create_mailbox()` 通过 `providers.get_provider_class("mailbox", item.driver_type)` 读取 `supports_fallback` 过滤候选列表。
- **收益**：彻底消除 `item.driver_type != "laoudo_api"` 硬编码，新增单邮箱固定驱动时只需自身声明 `supports_fallback = False`。

### Decision 5 (Mailbox): 收口 `InstantMailMailbox` 域名列表至驱动 + 服务层
- **方案**：在 `providers/mailbox/instant_mail.py` 新增类方法 `list_domain_options(cls) -> list[dict]`，直接复用类上 `DEFAULTS` 静态域名配置与 `temp-mail-io` 动态拉取逻辑，统一返回 `[{"value": "<service>::<domain>", "label": "<domain>（<label>）"}]`。`app/providers/provider_settings.py` 新增 `list_instant_mail_domains()`（经 `providers.get_provider_class("mailbox", "instant_mail_api")` 调用，遵守 AST 边界规则）；`api/provider_settings.py` 的 `/instant-mail-domains` 仅负责调用服务并捕获异常转为 HTTP 502。
- **收益**：消除 `api/` 层直接发上游 HTTP 请求及两处重复维护的静态域名列表。

### Decision 6 (Mailbox): `BaseMailbox` 提供统一默认轮询（`wait_for_code` / `wait_for_link`）
- **方案**：在 `BaseMailbox` 中提供受保护的模板钩子与共享轮询逻辑：
  - 简单驱动覆写 `_fetch_messages(self, account: MailboxAccount) -> list[tuple[str, str]]`（返回 `(mail_id, searchable_text)`）；
  - 需先拉列表再按需拉正文的两段式驱动（如 `duckmail`、`moemail`、`freemail`、`generic_http`、`instant_mail`、`ddg_email`）覆写 `_iter_new_messages(self, account: MailboxAccount, seen: set[str]) -> Iterable[tuple[str, str]]`，避免对 `seen` 中旧邮件发起多余详情请求；
  - `BaseMailbox.wait_for_code()` 与 `BaseMailbox.wait_for_link()` 改为具体默认实现（不再强制子类重复写超时循环、`seen` 去重、默认 `keyword=""`、默认 6 位码正则 `r'(?<!#)(?<!\d)(\d{6})(?!\d)'` 与 `extract_verification_link` 调用），特殊驱动（如 `tempmail_web` / `local_ms_pool`）若暂不动或有特殊需求仍可按需覆写。
- **收益**：大幅削减 ~400 行重复轮询样板代码，统一 `keyword=""` 与正则提取行为，`ddg_email` 也自动获得 `wait_for_link` 能力。

### Decision 7 (Mailbox): `BaseMailbox.on_registration_event` 收口 Outlook 自动打标
- **方案**：在 `BaseMailbox` 新增默认空钩子 `on_registration_event(self, account: MailboxAccount, event: str) -> list[str]`（返回 `[]`）；`FallbackMailbox` 覆写该方法并在内部经 `self._resolve_mailbox(account)` 委托子驱动执行；`OutlookEmailMailbox` 覆写该方法按 `event` 转发至既有 `mark_registration_success` / `mark_plus_success`。`app/providers/provider_factory.py` 的 `mark_outlook_mailbox_event()` 直接调用 `mailbox.on_registration_event(...)`（若 `shared_mailbox` 为 `None` 或抛出上下文缺失再回退 `create_saved_mailbox("outlook_email_api")`）。
- **收益**：彻底消除 `provider_factory.py` 中对私有方法 `_resolve_mailbox` 的反射与 `hasattr(mark_registration_success)` 判断，同时保留 `OutlookEmailMailbox` 既有公开方法不破坏原有单测。

## Risks / Trade-offs

- **[Risk] `SmsBowerProvider` 继承 `HeroSmsProvider` 间接继承 `ManagedSmsProvider`** → Mitigation：在单测中显式断言 `issubclass(HeroSmsProvider, ManagedSmsProvider)`、`issubclass(SmsBowerProvider, ManagedSmsProvider)` 为 `True`，且 `issubclass(SmsActivateProvider, ManagedSmsProvider)` 为 `False`。
