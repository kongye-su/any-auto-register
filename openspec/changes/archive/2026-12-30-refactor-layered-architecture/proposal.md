# Proposal

## Why

已在 `origin/refactor/account-schema` 分支基础上切出新分支 `refactor/layered-architecture`。通过 CodeGraph 对当前最新代码（323 个索引文件、5,910 个符号、15,384 条边，`codegraph cycles` 静态无循环导入）的实测扫描，当前账号/供给/代理表结构已完成 13 表重构（详见同仓 [refactor-account-schema/er-diagram.mmd](../refactor-account-schema/er-diagram.mmd)），但仓库仍存在两类亟待收敛的分层架构负担：

1. **前端形态冗余**：仓库同时维护 `electron/` 桌面外壳（含 PyInstaller 后端打包脚本与 `--solver` 冻结分支）和 `frontend/` React 网页前端，增加打包维护成本且与纯 Web 部署定位不符，需要优先移除 Electron 外壳，仅保留 React 网页前端。
2. **后端分层违规与职责聚合**：
   - 存在 5 个跨层旁路路由：`api/stats.py` 直连 `core.db` (`AccountModel`/`AccountStateModel`/`TaskLog`/`ProxyModel`)；`api/lifecycle.py` 直连 `core.lifecycle`；`api/sms.py` 直连 `core.base_sms` 与 `ProviderSettingsRepository`；`api/provider_settings.py`（`/test`）直连 `ProviderDefinitionsRepository`、`core.base_mailbox` 以及新增的 `providers.registry`（代理测试旁路）；`api/system.py`（`/version`）直连 `core.version` 与外网请求缓存；此外 HTTP 鉴权中间件 `core/auth.py` 错放在 `core/`。
   - 顶层 `domain/` 仅剩 6 个极薄纯 dataclass 文件（约 200 行、无领域逻辑），单独占一层徒增样板。
   - 后台守护混乱：`services/task_runtime.py` 被归在底层且被 `application/*` 反向调用空 `wake_up()`；`core/scheduler.py` 已完全冗余；`core/lifecycle.py` 混杂定时循环、6 张账号域表 SQLModel 读写与 ChatGPT 续期/CPA 硬编码；`services/solver_manager.py` + `turnstile_solver/` 混在 `services/` 中且开机无条件自启。
   - `core/` 反向依赖 `infrastructure/provider_*_repository`（17 处，不含单列任务的 `core/db.py`）和 `providers/*`（5 处），且 `platforms/tavily/plugin.py` 越层直连 `ProviderDefinitionsRepository` 与 `solver_manager`；`infrastructure/tasks_read_repository.py` 反向导入 `application.tasks`。

## What Changes

- 沉淀基于 `refactor/account-schema` 最新代码与新 13 表结构的现状基线图 [layered-architecture.mmd](./layered-architecture.mmd) 与渐进目标架构图 [layered-architecture-target.mmd](./layered-architecture-target.mmd)。
- **首要任务 — 移除 Electron 桌面外壳，仅保留 React 网页前端**：删除 `electron/` 目录并清理 `main.py` 与 `solver_manager.py` 中的 PyInstaller 冻结态分支。
- **收敛全部 5 个 API 跨层旁路并归位 HTTP 鉴权**：为 `api/stats.py`、`api/lifecycle.py`、`api/sms.py`、`api/provider_settings.py`（含邮箱与代理在线测试）、`api/system.py` 补齐 `application/` 用例与 `infrastructure/` 仓储/适配器；将 `core/auth.py`（`AuthMiddleware`）并入 `api/auth.py`。
- **删除冗余顶层 `domain/` 目录，压扁架构层级（L0–L6）**：将剩余 6 个 `domain/` 文件中的 `*Command` / `*Query` / `*Selection` 并入对应 `application/` 模块；将跨层共享的 `AccountRecord`、`ProxyRecord`、`TaskSummary`、`TaskEvent`、`TaskLogRecord`、`PlatformDescriptor`、`PlatformAction` 合并为单个零依赖文件 `core/schemas.py`。
- **归位后台守护线程至 `services/`（L2，不新建 `workers/` 目录）并支持前端按项开关**：
  - 明确 `services/` 为 L2 业务守护线程层（仅单向调用 `application/`）；保留 `services/task_runtime.py` 路径与 `wake_up()` 空实现，删除 `application/*` 对 `task_runtime` 的 4 处反向引用。
  - 删除冗余的 `core/scheduler.py`；彻底拆解 `core/lifecycle.py`：定时壳迁入 `services/lifecycle_worker.py`、业务编排收口 `application/lifecycle.py`、基于新 6 张账号表（`accounts`/`account_states`/`account_subscriptions`/`account_credentials`/`account_oauth_credentials`）的读写下沉 `infrastructure/accounts_repository.py`、ChatGPT 续期与 CPA 同步下沉 `platforms/chatgpt/`。
  - 在配置存储、API 与 React 前端设置页提供「后台守护线程、各定时子任务与本地 Turnstile Solver 开关」。
- **将本地 Turnstile Solver 归入 `providers/captcha/` 供给层**：迁移 `services/solver_manager.py` 与 `services/turnstile_solver/` 至 `providers/captcha/` 并合并去重；在 `BaseCaptcha` 增加 `ensure_ready()` 契约，在 `providers/registry.py` 增加 `startup_all()`/`shutdown_all()` 供 `main.py` 按开关预热与停机回收。
- **新增 `infrastructure/provider_factory.py` 统一承接「查库 + 造供给对象」**：将散落在 `core/base_*.py` 与 `core/registration/helpers.py` 中的供给工厂迁回 L4（适配新的 `provider_definitions` + `provider_settings(definition_id PK/FK)` 1:0..1 结构），经上下文传入 `core/`，一次性清零 `core -> infrastructure`（17 处）、`core -> providers`（5 处）与 `platforms/tavily -> infrastructure`（1 处）。
- **下沉任务仓储并拆分 `application/tasks.py`**：下沉 `tasks` / `task_events` 读写与认领至 `infrastructure/tasks_repository.py`（兼顾同级任务 [refactor-task-tables](../refactor-task-tables/design.md) 的表精简约定），拆分 `application/tasks.py` 并通过平台钩子移除 `application -> platforms` 硬编码。
- **延后单列项**：`core/db.py` 持久化内核归位 `infrastructure/persistence/`、剥离 `init_db()` 内的 `ProviderDefinitionsRepository().ensure_seeded()` 反向调用、以及 `core/registry.py` 对齐 `platforms/registry.py`，已单独拆至 [refactor-db-and-platform-registry](../refactor-db-and-platform-registry/proposal.md) 管理。

## Capabilities

### New Capabilities

<!-- 以架构收敛与重构为主，不新增对外业务能力规范；已在 .openspec.yaml 中声明 skip_specs: true -->

### Modified Capabilities

<!-- 保持现有 REST API 契约、新 13 表数据库语义与 React Web 核心行为不变，不修改 spec 级需求 -->

## Impact

- **受影响范围**：`electron/`（删除）、`frontend/`（新增守护/Solver 开关面板）、`main.py`、`api/`（18 个路由）、`services/`（纯化为 L2 业务守护线程）、`application/`（18 → 21 个服务模块）、`domain/`（6 个文件，拆分并删除目录）、`infrastructure/`（11 → 15 个仓储与运行时模块）、`core/`（新增零依赖 `core/schemas.py`，删 `auth.py`/`scheduler.py`/`lifecycle.py`，迁出供给工厂与具体驱动）、`platforms/`（12 个平台插件）、`providers/`（24 个模块，纳管本地 Turnstile Solver）。
- **协同关系**：
  - 数据库表结构直接基于当前分支已落地的 [refactor-account-schema](../refactor-account-schema/design.md) 13 表模型；
  - 任务表仓储下沉需兼容同级变更 [refactor-task-tables](../refactor-task-tables/design.md)；
  - 邮箱驱动归位需兼容同级变更 [remove-local-ms-pool](../remove-local-ms-pool/proposal.md)；
  - `core/db.py` 外迁与 `core/registry.py` 对齐由 [refactor-db-and-platform-registry](../refactor-db-and-platform-registry/proposal.md) 独立推进。
