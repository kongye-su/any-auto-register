# Design

## Context

动机与背景见 [proposal.md](./proposal.md)。当前基线与渐进目标分层架构图分别位于：
- 当前分支现状基线（基于 `refactor/account-schema` 实测）：[layered-architecture.mmd](./layered-architecture.mmd)
- 渐进目标架构（v7，基于 `refactor/account-schema` 对齐，包含 Electron 移除 + 5 个 API 旁路修正 + `core/auth.py` 归位 `api/` + 删除 `domain/` 压扁为 L0–L6 + `services/` 归位 L2 纯守护线程层 + 删除 `scheduler` & 拆解 `lifecycle` + Turnstile Solver 归入 `providers/captcha/` + `infrastructure/provider_factory.py`）：[layered-architecture-target.mmd](./layered-architecture-target.mmd)

### 当前分支（`refactor/account-schema`）数据库表结构基线（13 张表）

本重构直接基于当前分支 `core/db.py` 已落地的 13 张新表（ER 图见 [../refactor-account-schema/er-diagram.mmd](../refactor-account-schema/er-diagram.mmd)）：

| 数据域 | 表名 / SQLModel | 关键结构特征（重构仓储时必须对齐） |
| --- | --- | --- |
| **账号域（6 表）** | `accounts` (`AccountModel`)<br>`account_states` (`AccountStateModel`)<br>`account_subscriptions` (`AccountSubscriptionModel`)<br>`account_credentials` (`AccountCredentialModel`)<br>`account_oauth_credentials` (`AccountOAuthCredentialModel`)<br>`account_provider_resources` (`AccountProviderResourceModel`) | `account_overviews`、`provider_accounts`、`provider_resources` 与 `core/account_graph.py` **均已删除**。账号本体与「账号状态（`account_states`）」「订阅状态（`account_subscriptions`，含 `expires_at` / `usage_json`）」「非 OAuth 凭据（`account_credentials`，1:0..1）」「OAuth 凭据（`account_oauth_credentials`，1:0..1）」正交解耦并按需 `1:0..1` 落行；外部绑定资源统一落 `account_provider_resources` (`1:0..N`)。 |
| **供给配置域（2 表）** | `provider_definitions` (`ProviderDefinitionModel`)<br>`provider_settings` (`ProviderSettingModel`) | `provider_definitions` 已删除 `enabled`、`auth_modes_json`、`default_auth_mode`；`provider_settings` 改为以 `definition_id`（`PK, FK -> provider_definitions.id ON DELETE CASCADE`）建立物理 `1:0..1` 关联（已删除 `id`/`provider_type`/`provider_key`/`auth_mode`/`metadata_json`），并支持 `with_field_defaults()` 与 `proxy` 类动态代理供给。 |
| **全局配置（1 表）** | `configs` (`ConfigItem`) | `key (PK) / value` 扁平键值配置（后续承载后台守护与本地 Solver 开关）。 |
| **任务域（3 表）** | `tasks` (`TaskModel`)<br>`task_events` (`TaskEventModel`)<br>`task_logs` (`TaskLog`) | 与同级待实施变更 [refactor-task-tables](../refactor-task-tables/design.md) 协同：任务仓储实现应避免依赖拟删字段 `tasks.updated_at`、`payload_json.platform` 与 `task_logs.detail_json`，并兼容 `task_events.task_id` 级联外键。 |
| **代理池（1 表）** | `proxies` (`ProxyModel`) | 已删除 `region` 列，仅含 `id / url(UK) / success_count / fail_count / is_active / last_checked`。 |

> **已在该分支提前消除的历史债**：`platform_capability_overrides` 表及对应的 `api/application/infrastructure/domain` 4 个文件已删除；`core/registry.py`（54 行）已回归纯内存注册表且 `BasePlatform.__init__` 不再查库；`core/db.py` 旧迁移代码已清空；`customer_portal_api/` 已移除。

### CodeGraph 实测的当前主要架构问题（`refactor/account-schema` 分支）

| 编号 | 问题类型 | 实测范围/依赖数 | 典型位置 |
| --- | --- | --- | --- |
| P0 | **Electron 桌面外壳与冻结分支冗余** | `electron/` 整目录 + `main.py` / `solver_manager.py` frozen 分支 | `electron/main.js`、`electron/electron-builder.yml`、`electron/build-backend.sh` 以及 `main.py` 中 PyInstaller 静态钩子与 `--solver` 分支；首要步骤移除，统一为纯 React Web 前端。 |
| P1 | **核心层反向依赖基础设施与供给实现** | `core -> infrastructure` (18，含 `db.py` 1 处)<br>`core -> providers` (5)<br>`core -> platforms` (1，仅 `lifecycle.py`)<br>`core -> services` (1) | `core/base_captcha.py`、`base_mailbox.py`、`base_platform.py`、`base_vision.py`、`proxy_providers.py`、`registration/helpers.py` 混入「查库 + 造供应商」工厂（17 处）与具体 `providers.*` 导入（5 处）；`core/lifecycle.py` 硬编码 `platforms.chatgpt.token_refresh`；`core/base_platform.py` 直启 `services.solver_manager`；`core/db.py` 反向 seed（已单列至 `refactor-db-and-platform-registry`）。 |
| P2 | **基础设施反向依赖应用层** | `infrastructure -> application` (1) | `infrastructure/tasks_read_repository.py` 反向导入 `application.tasks` 中的 `get_task` / `list_tasks` / `list_task_events`。 |
| P3 | **应用层与后台运行时双向耦合** | `application -> services` (4)<br>`services -> application` (1) | `application/account_checks.py`、`actions.py`、`grok_oauth.py`、`task_commands.py` 反向导入 `services.task_runtime` 调用空函数 `wake_up()`，而 `services/task_runtime.py` 本身只单向调用 `application.tasks`。 |
| P4 | **API 路由跨层旁路与中间件错位** | `api -> core` (6)<br>`api -> infrastructure` (2)<br>`api -> providers` (1) | `api/stats.py` 直查 `TaskLog`/`ProxyModel`/`AccountModel`/`AccountStateModel`；`api/lifecycle.py` 直调 `core.lifecycle`；`api/sms.py` 直连 `HeroSmsProvider`/`SmsBowerProvider` 与 `ProviderSettingsRepository`；`api/provider_settings.py`（`/test`）直连 `ProviderDefinitionsRepository`、`MAILBOX_FACTORY_REGISTRY` 与 `providers.registry`（`proxy` 测试）；`api/system.py`（`/version`）直连 `core.version` 与路由内缓存；`core/auth.py` 将 FastAPI `AuthMiddleware` 错放在 `core/`。 |
| P5 | **应用层巨型模块与平台硬编码** | `application -> core` (24)<br>`application -> platforms` (4) | `application/tasks.py` 混杂 ORM 读写、任务锁、4 类任务执行与后置回调；`application/account_exports.py`、`grok_oauth.py`、`tasks.py` 硬编码导入 `platforms.chatgpt.cpa_upload` 与 `platforms.grok.protocol_mailbox`。 |
| P6 | **核心层过载与 `domain/` 独立层多余** | `core/` 38 文件、`domain/` 6 个极薄文件 | `core/` 仍混杂冗余的 `scheduler.py`、527 行 `lifecycle.py`、具体邮箱/SMS 驱动；`domain/` 仅剩 6 个纯 dataclass 文件（无领域逻辑），单独占一层徒增样板。 |

## Goals / Non-Goals

**Goals:**
- **优先移除 Electron 桌面外壳**（`electron/` 及配套 PyInstaller 冻结分支），仅保留 React 网页前端（`frontend/`）。
- 建立清晰、务实、可由自动化脚本校验的**单向分层依赖规则**（删除多余的 `domain/` 独立层，压扁为 L0–L6）：
  `frontend (L0 React Web SPA)` → `main.py (L1 组合根)` → `api / services (L2 入站路由与守护线程)` → `application (L3 应用用例层)` → `infrastructure (L4 仓储与运行时适配)` → `core (L5 纯契约/框架/schemas.py)` ← `platforms / providers (L6 插件扩展层)`。
- 全面消除 5 个 API 路由跨层旁路（含 `api/provider_settings.py -> providers.registry`）与 `core/auth.py` 错位。
- 明确 `services/` 为 L2 纯后台守护线程层，删除 `core/scheduler.py`，彻底拆解 `core/lifecycle.py`，将 Turnstile Solver 归入 `providers/captcha/`，并在前端提供后台守护线程与本地 Solver 开关。
- 新增 `infrastructure/provider_factory.py` 收口全部「查库 + 造供给对象」逻辑，一口气消除 `core -> infrastructure/providers` 与 `tavily -> infrastructure` 反向/越层依赖。
- 保持对外 REST API 契约、新 13 表数据库结构与全部测试兼容。

**Non-Goals:**
- 不修改 `refactor-account-schema` 已定稿的 13 张新表业务语义；`tasks` / `task_events` / `task_logs` 的表结构裁剪由同级变更 `refactor-task-tables` 负责。
- 不删除 `core/desktop_apps.py`（IDE 账号切换能力）或 `frontend/src/components/UpdateBanner.tsx`（Web 版本检测）。
- 不在本变更中迁移 `core/db.py` 至 `infrastructure/persistence/` 或重排 `core/registry.py`（已独立拆至 `refactor-db-and-platform-registry`）。
- 不重写 12 个 `platforms/*` 内部的协议逆向与浏览器自动化逻辑。

## Decisions

### Decision 1: 优先移除 Electron 桌面外壳，统一为纯 React Web 前端架构
- **方案**：删除 `electron/` 目录全部文件，清理 `main.py` 与 `solver_manager.py` 中的 PyInstaller 冻结态（`sys.frozen` / `--solver` / `if False` 静态钩子）专用逻辑，仅保留源码/Docker 模式下 React (`frontend/`) 构建至 `static/` 并由 FastAPI 托管（或 Vite 开发代理）的标准 Web 形态。
- **理由**：去除 Electron 与 PyInstaller 打包约束后，入口与子进程管理大幅简化，后续模块拆分无需维护 `--hidden-import` 清单。

### Decision 2: 全面收口 5 个 API 跨层旁路路由并归位 `core/auth.py`
- **方案**：逐一收口 `api/` 全部跨层导入，做到 18 个路由零 `core/`、零 `infrastructure/`、零 `providers/` 直连：
  1. `api/stats.py`（5 个统计接口）：新增 `infrastructure/stats_repository.py`（基于新表 `TaskLog`、`ProxyModel`[无 `region`]、`AccountModel`、`AccountStateModel.account_status` 执行 SQLModel 聚合查询）与 `application/stats.py`（`StatsService`），移除路由层对 `sqlmodel` 与 `core.db` 的直接访问。
  2. `api/lifecycle.py`（手动触发、状态查询与守护开关）：与 `services/lifecycle_worker.py` 共享 `application/lifecycle.py`（`LifecycleService`）；`GET /api/lifecycle/status` 与守护开关控制直接对接同属 L2 的 `services/lifecycle_worker.py` 公开方法，移除对 `core.lifecycle` 及私有属性 `_running` 的直接访问。
  3. `api/sms.py`（HeroSMS + SMSBower 10 个查询接口）：新增 `infrastructure/sms_runtime.py`（读取新表 `ProviderSettingsRepository` 并构造 `HeroSmsProvider`/`SmsBowerProvider`）与 `application/sms.py`（`SmsService`），路由层仅做参数校验与 `400`/`502` 映射。
  4. `api/provider_settings.py`（`POST /test` 邮箱与动态代理在线测试）：新增 `infrastructure/provider_test_runtime.py`（统一封装邮箱 `MAILBOX_FACTORY_REGISTRY` 探活与动态代理 `providers.registry.create_provider("proxy", ...)` 探活，调用 `with_field_defaults()` 合并默认字段），并将 `test_provider` 用例收口进 `application/provider_settings.py`（`ProviderSettingsService.test_provider`），一举消除路由层对 `ProviderDefinitionsRepository`、`MAILBOX_FACTORY_REGISTRY` 与 `providers.registry` 3 处越层导入。
  5. `api/system.py`（`GET /version`）：将 `core.version.__version__` 读取、GitHub Release 拉取与 10 分钟线程安全缓存下沉至 `infrastructure/system_runtime.py`，在 `application/system.py`（`SystemService`）补充 `get_version()` 与语义版本比较。
  6. `core/auth.py`（`AuthMiddleware`）：移出 `core/` 并入 `api/auth.py`（复用统一 `APP_PASSWORD` 读取），更新 `main.py` 导入并删除 `core/auth.py`。

### Decision 3: 删除冗余顶层 `domain/` 目录，采用「一分为二」的轻量契约落点
- **方案**：删除 `domain/` 顶层目录（当前剩余 6 个文件：`accounts`/`actions`/`platforms`/`proxies`/`task_logs`/`tasks`，共 ~200 行纯 dataclass），按真实使用方拆为两处，**不引入重型 `domain/ports/` DDD 样板**：
  1. **应用层入参（`*Command`、`*Query`、`*Selection`）→ 直接并入对应 `application/` 模块**（如 `AccountQuery` / `AccountCreateCommand` / `AccountUpdateCommand` / `AccountExportSelection` / `AccountDeleteCommand` 并入 `application/accounts.py`，`ActionExecutionCommand` 并入 `application/actions.py`，`ProxyCreateCommand` / `ProxyBulkCreateCommand` 并入 `application/proxies.py`），使 `api/` 100% 仅依赖 `application/`（及同层只读守护状态）。
  2. **跨 `application/` 与 `infrastructure/` 共享的轻量数据对象（`AccountRecord`、`AccountStats`、`ProxyRecord`、`ProxyCheckSummary`、`TaskSummary`、`TaskProgress`、`TaskEvent`、`TaskLogRecord`、`PlatformDescriptor`、`PlatformCapabilities`、`PlatformAction`、`ActionParameter`、`ActionExecutionResult`）→ 合并为单个零外部依赖文件 `core/schemas.py`**，对齐新 13 表正交字段（`state`/`subscription`/`credentials`/`oauth`/`provider_resources`，无 `region`/`cashier_url`），保持业务层与底层表模型的清晰隔离。

### Decision 4: 以 `services/` 作为 L2 纯后台守护线程层，删除 `core/scheduler.py`、拆解 `core/lifecycle.py`、Turnstile Solver 归入 `providers/captcha/`
- **方案**：
  1. **不新建 `workers/` 目录，纯化 `services/` 为 L2 业务守护线程层（与 `api/` 并列）**：
     - 保留 `services/task_runtime.py` 原路径与 `TaskRuntime.wake_up()` 空实现，删除 `application/account_checks.py`、`actions.py`、`grok_oauth.py`、`task_commands.py` 中对 `task_runtime` 的全部 4 处反向引用与调用，彻底消除 `application <-> task_runtime` 双向耦合。
     - **直接删除 `core/scheduler.py`** 及其在 `main.py` 中的启停（其 `check_trial_expiry()` 检查 `AccountSubscriptionModel.expires_at` 的逻辑已被 `flag_expiring_trials()` 以 60s 周期完全覆盖，且 `check_accounts_valid()` 为全仓零调用死代码）。
     - **彻底拆解并删除 `core/lifecycle.py`**：
       - 定时循环壳（原 `LifecycleManager` ~70 行）迁入 `services/lifecycle_worker.py`，仅单向向下调用 `application/lifecycle.py`，暴露公开只读 `get_status()` 与动态启停控制；
       - 业务编排收口至 `application/lifecycle.py`（`LifecycleService`），同时承接 `api/lifecycle.py` 手动触发与 `services/lifecycle_worker.py` 定时触发；
       - 账号状态与订阅过期读写下沉至 `infrastructure/accounts_repository.py`，**严格基于新 6 张账号域表**：`flag_expiring_trials` 查询 `AccountSubscriptionModel.where(subscription_status == "trial")` 检查 `expires_at`（并将逐条提交改为批量事务提交）；`check_accounts_validity` 更新 `AccountStateModel` 与 `AccountSubscriptionModel`；`refresh_expiring_tokens` / `refresh_and_sync_cpa` 读写 `AccountOAuthCredentialModel`、`AccountCredentialModel`、`AccountStateModel`；
       - 硬编码的 ChatGPT Token 续期与 `refresh_and_sync_cpa` 下沉回 `platforms/chatgpt/`（复用 `token_refresh.py` 与 `cpa_upload.py`），经由 `infrastructure/platform_runtime.py` 与平台标准钩子调用，消除 `core -> platforms.chatgpt` 反向依赖。
  2. **前后端提供「后台守护线程、分项定时任务与本地 Solver 开关」**：
     - 在 `configs` 表与 `api/lifecycle.py` / `api/system.py` 新增守护总开关、分项定时开关（过期预警、有效性检测、Token 续期、CPA 同步）与本地 Turnstile Solver 开机自启开关（默认按需懒启动，不再无条件下载/拉起 Camoufox）；
     - `frontend/` 设置页新增可视化开关面板，实时联动后台守护与本地 Solver。
  3. **将 Turnstile Solver 归入 `providers/captcha/` 供给层**：
     - 将 `services/solver_manager.py` 与 `services/turnstile_solver/` 迁入 `providers/captcha/` 并与 `providers/captcha/local_solver.py` 内重复的 `start_solver()` 合并去重；
     - 在 `core/base_captcha.py`（`BaseCaptcha`）定义默认空实现的 `ensure_ready()` 契约，由 `LocalSolverCaptcha` 覆写按需拉起本地 Solver，消除 `core/base_platform.py` 与 `platforms/tavily/plugin.py` 对 `solver_manager` 的越层直启；
     - `providers/registry.py` 提供 `startup_all()`（按开关预热）与 `shutdown_all()`（停机回收子进程）供 `main.py` 统一调用；`infrastructure/health_runtime.py` 与 `infrastructure/system_runtime.py` 经供给层查询/启停本地 Solver。
  4. **下沉任务仓储并拆分 `application/tasks.py`**：
     - 新增 `infrastructure/tasks_repository.py` 承接 `TaskModel` / `TaskEventModel` 读写、状态变更与认领（兼顾同级任务 `refactor-task-tables` 的字段精简约定，不依赖 `tasks.updated_at` 与 `payload_json.platform`），改写 `infrastructure/tasks_read_repository.py` 直接读取仓储，清零 `infrastructure -> application` 反向依赖；
     - 将 `application/tasks.py` 拆分为任务命令、任务执行调度与 4 类任务处理器（`register` / `account_check` / `platform_action` / `oauth`），消除 `application/grok_oauth.py` 与 `application/registration_followups.py` 对 `core.db` (`engine`) 的直连。

### Decision 5: 新增 `infrastructure/provider_factory.py` 承接「查库 + 造供给对象」，并用平台钩子替代硬编码导入
- **方案**：
  1. **将「查数据库配置 + 实例化具体供应商」的工厂从 `core/` 整体迁回 L4 `infrastructure/provider_factory.py`**：
     - 适配新表 `provider_definitions` + `provider_settings(definition_id PK/FK)` 及 `with_field_defaults()`，统一承接散落在 `core/base_captcha.py`、`core/base_mailbox.py`、`core/base_vision.py`、`core/proxy_providers.py`、`core/registration/helpers.py` 中的 `create_captcha_solver()`、`has_captcha_configured()`、`create_mailbox()`、`create_vision_solver()`、`create_proxy_provider()`、`build_phone_callbacks()` 等工厂函数；
     - 在 L4 同层调用 `ProviderDefinitionsRepository` / `ProviderSettingsRepository` 读取配置，向下调用 L6 `providers/registry.py` 的 `create_provider()` 构造具体实现；
     - `core/base_*.py` 回归纯抽象基类（零 `infrastructure`、零 `providers` 反向依赖）；
     - 注册任务由 `application/tasks.py` / `infrastructure/platform_runtime.py` 通过 `RegisterConfig` / `RegistrationContext` 传入造好的供给实例（或工厂）；
     - `platforms/tavily/plugin.py` 移除对 `ProviderDefinitionsRepository` 的越层查询，统一调用 `captcha_solver.ensure_ready()`。
  2. **平台能力钩子替代 `application/` 对具体平台插件的硬编码导入**：
     - 在 `BasePlatform` 增加默认空实现的后置钩子（如 `on_registered()` 承接 ChatGPT CPA 自动上传）与导出/OAuth 扩展点，经 `infrastructure/platform_runtime.py` 调用，移除 `application/account_exports.py`、`application/grok_oauth.py`、`application/tasks.py` 对 `platforms.chatgpt.cpa_upload` 与 `platforms.grok.protocol_mailbox` 的直接导入。

### Decision 6: 瘦身 `core/` 与同级 OpenSpec 变更的清晰边界
- **方案**：
  - 将 `core/base_mailbox.py`、`core/base_sms.py` 中的具体供应商实现及 `core/outlook_email_mailbox.py`、`core/generic_http_mailbox.py` 归位至 `providers/mailbox/` 与 `providers/sms/`（若同级任务 `remove-local-ms-pool` 已先行删除 `core/local_ms_mailbox.py` 则无需迁移；否则一并迁出或待其删除）；
  - `core/db.py` 迁入 `infrastructure/persistence/` 与 `core/registry.py` 对齐 `platforms/registry.py` 交给独立任务 [refactor-db-and-platform-registry](../refactor-db-and-platform-registry/design.md) 完成；
  - `core/` 最终保留抽象契约、`core/schemas.py`、注册流程框架（`core/registration/`、`core/executors/`）及通用工具（`http_client`、`tls`、`chromium`、`oauth_browser`、`proxy_pool`、`desktop_apps`、`any2api_sync`、`datetime_utils`、`version`）。

### Decision 7: 引入自动化分层架构守护测试
- **方案**：在 `tests/test_architecture_layers.py` 中使用 Python AST 扫描全仓导入，校验 L0–L6 单向依赖矩阵，在重构各阶段逐步消减豁免列表直至仅剩单列任务 `refactor-db-and-platform-registry` 的 1 项豁免（最终双任务完成后清零）。

## Risks / Trade-offs

- **[与同级未执行 OpenSpec 变更的交互]** → 本分支上还存在 `refactor-task-tables` 与 `remove-local-ms-pool` 两个待执行变更；任务 4.6（任务仓储下沉）应提前兼容 `refactor-task-tables` 字段裁剪，任务 6.1（具体邮箱驱动归位）应检测 `core/local_ms_mailbox.py` 是否仍存在。
- **[移除 Electron 时误伤 Web 能力或 IDE 切号]** → 明确保留 `frontend/src/components/UpdateBanner.tsx` 与 `core/desktop_apps.py`，仅删除 `electron/` 目录及 PyInstaller 冻结分支。
- **[大量测试直接 monkeypatch `core.db`、`core.base_sms` 或 `application.tasks` 内部符号]** → 拆分与搬移阶段按模块逐批迁移，必要时短期保留薄兼容导入并逐批更新测试引用，确保每阶段全量 `pytest` 通过（重点守护 `tests/test_account_schema.py` 与 `tests/test_account_refactor_contract.py`）。

## Migration Plan

1. **阶段 1（移除 Electron 桌面外壳）**：删除 `electron/` 及 `main.py` / `solver_manager.py` 的 PyInstaller 冻结分支，验证纯 React Web 前端与 FastAPI 静态托管。
2. **阶段 2（落地分层守护测试）**：落地 `tests/test_architecture_layers.py` 记录当前基线豁免项。
3. **阶段 3（收口 API 旁路、归位 `auth`、删除 `domain/`）**：修正 5 个旁路路由（含 `provider_settings` 动态代理测试旁路）、将 `core/auth.py` 并入 `api/auth.py`、拆分并删除 `domain/`（生成 `core/schemas.py`）。
4. **阶段 4（纯化 `services/`、拆解 `scheduler`/`lifecycle`、Turnstile Solver 归位 `providers/captcha/`、下沉任务仓储）**：删除 `core/scheduler.py`、按新 6 张账号表拆解 `core/lifecycle.py`、落地前端守护与 Solver 开关、将 Solver 归入 `providers/captcha/`、下沉 `infrastructure/tasks_repository.py` 并拆分 `application/tasks.py`。
5. **阶段 5（供给工厂归位 L4 与解耦平台硬编码）**：新增 `infrastructure/provider_factory.py`（适配新 `provider_settings(definition_id)` 表）并经上下文传入 `core/`，清零 `core -> infrastructure/providers` 与 `tavily -> infrastructure`；通过平台钩子清零 `application -> platforms`。
6. **阶段 6（`core/` 驱动归位与全量验证）**：将具体邮箱/SMS 驱动迁入 `providers/`，核对 `main.py` 组合根启停顺序，收紧架构守护测试并更新目标架构图。
7. **回滚策略**：每阶段独立提交 Commit，对外 REST API 与 13 表 Schema 保持向后兼容，可按单阶段独立回滚。
