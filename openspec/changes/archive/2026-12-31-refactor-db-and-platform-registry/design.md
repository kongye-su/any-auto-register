# Design

## Context

背景与问题见 [proposal.md](./proposal.md)，最终目标架构见 [layered-architecture-target.mmd](./layered-architecture-target.mmd)。

当前代码库已完成 `refactor-layered-architecture`（AST 守卫仅剩 `core/db.py -> infrastructure` 与 `core/registry.py -> platforms` 2 条豁免），但在实际目录与分层体验上存在三点核心问题：
1. 顶层 7 层结构（`api` / `services` / `application` / `infrastructure` / `core` / `platforms` / `providers`）对当前项目体量过重，`infrastructure/` 独立成层后仅被 `application/` 调用，催生了多个过薄的 `*_runtime.py` 转接文件；
2. 不同业务功能混放在平铺的技术目录中，同时 `core/` 仍混杂数据库模型、插件基类、平台注册表、平台专用执行器以及废弃的 `provider_drivers.py`；
3. 本地桌面端切号与状态检测功能（`core/desktop_apps.py` + 5 个平台的 `switch.py` / `switch_account` / `switch_desktop`）已确认不再需要，应整套清理。

## Goals / Non-Goals

**Goals:**
- 采用 **方案 B + Base/Executors 全拆出 + 移除桌面端切号**，将后端重组为 **4 大功能逻辑区 / 6 个清晰顶层包**：`api/`、`app/`（按功能域分组）、`db/`、`core/`、`platforms/`、`providers/`（加上 `main.py` 与 `frontend/`）。
- 彻底删除 `infrastructure/`、`services/`、`application/` 三个旧顶层目录，删除死文件 `core/provider_drivers.py`，并整套删除本地桌面端切号功能与状态检测代码。
- 将全部数据库代码（13 张表、`engine`、纯 `init_db()`、`config_store`、`account_display`、`platform_accounts` 与全部 10 个 `*_repository.py`）集中收拢至顶层 `db/`，且 `db/` 只被 `app/` 与 `main.py` 调用。
- 将插件抽象基类、执行器与注册表拆归对应插件包：`platforms/base.py` + `platforms/registry.py` + `platforms/executors/`，以及 5 类 `providers/<type>/base.py` + `providers/registry.py`；同步消除 `providers/` 和 `platforms/` 中全部 5 处 `config_store` 直读。
- 让 `core/` 只保留纯共享数据对象（`schemas.py` 含 `Account`/`AccountStatus`）、注册流水线引擎（`registration/`）及无状态基础工具（`core/base_identity.py` 重命名为 `core/identity.py`，彻底消除 `core/` 中任何 `base*.py`）。
- 简化 `tests/test_architecture_layers.py` 为 5 条清晰底线规则，实现 **0 豁免、0 循环依赖**。

**Non-Goals:**
- 不改动 13 张新表的任何字段、外键或索引（任务表裁剪由 `refactor-task-tables` 负责）。
- 前端仅移除 `frontend/src/pages/Accounts.tsx` 中已下线的 `desktop_app_state` 桌面端状态展示，不改其他页面与交互。
- 不保留任何旧路径 re-export 兼容壳（遵循 `AGENTS.md` 无向后兼容政策）。

## Decisions

### Decision 1: 保留集中式 `api/`，拆掉 `infrastructure/` 与 `services/`，重组为按功能域分组的 `app/`
- **方案**：
  - `api/` 保持全部 18 个路由文件 + `api/auth.py` 集中管理，但所有导入统一指向 `app/<域>/...`。
  - 新建 `app/`，按 5 个高内聚业务域分子目录，把原 `application/`、`services/` 后台守护、原 `infrastructure/` 运行时与工厂、以及 `core/proxy_pool.py` / `core/any2api_sync.py` 归入对应业务域：
    - `app/accounts/`：`accounts.py`、`account_checks.py`、`account_exports.py`、`account_imports.py`、`grok_oauth.py`
    - `app/tasks/`：`tasks.py`、`tasks_query.py`、`task_commands.py`、`task_logs.py`、`task_logger.py`、`registration_followups.py`、`task_handlers/`、`task_runtime.py`（原 `services/task_runtime.py`）
    - `app/platforms/`：`platforms.py`、`actions.py`、`platform_runtime.py`（原 `infrastructure/platform_runtime.py`）
    - `app/providers/`：`provider_definitions.py`、`provider_settings.py`、`proxies.py`、`sms.py`、`provider_factory.py`、`proxy_pool.py`（原 `core/proxy_pool.py`）；原过薄的 `provider_test_runtime.py` 与 `sms_runtime.py` 直接内联至 `provider_settings.py` 与 `sms.py`
    - `app/system/`：`config.py`、`stats.py`、`health.py`、`system.py`、`lifecycle.py`、`lifecycle_worker.py`（原 `services/lifecycle_worker.py`）、`any2api_sync.py`（原 `core/any2api_sync.py`）；原过薄的 `health_runtime.py` 与 `system_runtime.py` 直接内联至 `health.py` 与 `system.py`
- **理由**：彻底移除“只被应用层调用”的多余 `infrastructure/` 层，同时让业务代码按功能域聚合，找一个功能的编排、工厂和后台守护都在同一个子目录内。

### Decision 2: 数据库代码独立成顶层 `db/`，剥离 `init_db()` 反向 seed
- **方案**：
  - 新建顶层 `db/` 目录，集中存放全部数据库相关模块：
    - 底座：`db/database.py`（原 `core/db.py`，13 张表 ORM + `engine` + `enable_sqlite_foreign_keys` + `save_account` + 纯 `init_db()`）、`db/config_store.py`、`db/account_display.py`、`db/platform_accounts.py`；
    - 仓储：全部 10 个原 `infrastructure/*_repository.py` 移入 `db/`（`accounts_repository.py`、`account_oauth_repository.py`、`stats_repository.py`、`tasks_repository.py`、`tasks_read_repository.py`、`task_logs_repository.py`、`config_repository.py`、`proxies_repository.py`、`provider_definitions_repository.py`、`provider_settings_repository.py`）。
  - `db/database.py:init_db()` 只做纯建表 `SQLModel.metadata.create_all(engine)`；由 `main.py` 启动 `lifespan` 按序执行：
    1. `init_db()`（建表）
    2. `ProviderDefinitionsRepository().ensure_seeded()`（写入内置供应商默认定义）
    3. `platforms.registry.load_all()` & `providers.registry.load_providers()`（扫描插件）
    4. `providers.registry.startup_all(autostart_solver=config_store.get(...) == "true")`（按开关预热 Solver）
    5. 启动 `app.tasks.task_runtime` 与 `app.system.lifecycle_worker`
- **理由**：数据库表结构、引擎、会话与全部 CRUD 集中在一个直白目录 `db/` 中，且只被 `app/` 与 `main.py` 单向调用，彻底根除 `db -> repository` 或 `core -> db` 的倒置问题。

### Decision 3: 彻底拆出 `core/` 中的基类与执行器，并整套删除桌面端切号功能
- **方案**：
  - **纯数据对象留 `core/schemas.py`**：将原 `core/base_platform.py` 中的 `Account`、`AccountStatus` 移入 `core/schemas.py`，使 `db/` 仅依赖 `core/schemas.py`，完全不依赖 `platforms/`。
  - **供给基类进 `providers/<type>/base.py`**：
    - `core/base_mailbox.py` → `providers/mailbox/base.py`
    - `core/base_sms.py` → `providers/sms/base.py`
    - `core/base_captcha.py` → `providers/captcha/base.py`
    - `core/base_vision.py` → `providers/vision/base.py`
    - `core/proxy_providers.py` → `providers/proxy/base.py`
    - `providers/registry.py` 的扫描循环显式跳过 `*.base`，且 `startup_all(autostart_solver: bool = False)` 由 `main.py` 传入布尔值，不再直读 `config_store`。
  - **平台基类、执行器与注册表进 `platforms/`**：
    - `core/base_platform.py`（剩余 `BasePlatform`、`RegisterConfig`、`OAuthWorker` + 新增轻量 `ProxyPoolProtocol`，并移除 `_handle_switch_desktop`）→ `platforms/base.py`
    - `core/registry.py` → `platforms/registry.py`
    - `core/executors/` + `core/base_executor.py` → `platforms/executors/`（`base.py`、`playwright.py`、`protocol.py`；全仓仅 `platforms/base.py` 与平台插件使用）
    - 4 处 `platforms/*`（`chatgpt/cpa_upload.py`、`chatgpt/plugin.py`、`github/browser_register.py`、`grok/protocol_mailbox.py`）改为由 `app/platforms/platform_runtime.py` 通过入参或 `config_getter` / `config_setter` 回调注入，不再直接 import `config_store`。
  - **整套删除本地桌面端切号与状态检测**：
    - 删除 `core/desktop_apps.py` 及 5 个平台的 `platforms/{chatgpt,cursor,kiro,trae,windsurf}/switch.py`；
    - 清理 `core/capability_registry.py` 中的 `switch_desktop` 定义、5 个 `plugin.py` 中的 `switch_account`/`switch_desktop`/`desktop_app_state` 代码、`app/platforms/platform_runtime.py` 中的 `STATEFUL_ACTION_IDS` 切号项与 `desktop_app_state` 映射，以及 `frontend/src/pages/Accounts.tsx` 中的 `desktop_app_state` 展示逻辑和相关测试。
  - **彻底净化 `core/`**：
    - `core/base_identity.py` 重命名为 `core/identity.py`（消除误导性 `base_` 前缀）；
    - 删除废弃死文件 `core/provider_drivers.py`；
    - 最终 `core/` 中没有任何 `base*.py`，只保留纯数据对象、注册流水线框架和无状态工具。
- **理由**：插件基类与实现同包内聚，`core/` 彻底减负且无命名歧义，移除不再需要的本地桌面端切号后，平台代码与前端账号页也更简洁。

### Decision 4: 用极简 5 条功能边界替代原 7 层阶梯规则
- **方案**：更新 `tests/test_architecture_layers.py`：
  - `ALLOWED_IMPORTS`：
    - `"api": {"api", "app"}`
    - `"app": {"app", "db", "platforms", "providers", "core"}`
    - `"db": {"db", "core"}`
    - `"platforms": {"platforms", "providers", "core"}`（附加精确校验：`platforms` 导入 `providers` 时仅允许 `providers.<type>.base` 契约模块，不得直接导入具体驱动实现）
    - `"providers": {"providers", "core"}`
    - `"core": {"core"}`
  - `BASELINE_EXEMPTIONS = set()`（清零！）
  - 将已废弃顶层目录 `{"domain", "application", "infrastructure", "services"}` 加入禁入集合，防止旧路径回流。
- **理由**：规则简短直觉、不逼迫开发者制造无意义的中间层，同时牢牢守住 `core`、`providers`、`platforms`、`db` 四块不可倒置的底线。

## Risks / Trade-offs

- **[全仓导入路径改动面较大，含 12 个平台插件、20+ 供给驱动与全部单测]** → 严格按 4 个阶段推进与本地提交，每阶段独立通过定向 + 全量 `pytest` 后再提交。
- **[删除 `switch_account`/`switch_desktop` 可能触发旧单测或前端 lint/typecheck 报错]** → 删除时用 `codegraph` 与全仓检索一次性清理对应单测断言与 `Accounts.tsx` 字段引用，验证 `pytest`、`npm run lint`、`npm run build` 全绿。
- **[`tests/conftest.py` 与单测直接 monkeypatch 旧路径字符串]** → 在阶段 2 与阶段 3 全局排查所有 `monkeypatch.setattr("...")` / `unittest.mock.patch("...")` 路径，确保测试隔离不漏网。
