# Proposal

## Why

在 `refactor-layered-architecture` 归档落地后，虽然历史跨层违规已基本清零，但在继续收尾最后 2 条 AST 豁免（`core/db.py -> infrastructure`、`core/registry.py -> platforms`）的复盘中，暴露出当前目录与分层设计对本项目体量而言**过度复杂且内聚性差**：

1. **`infrastructure/` 单独占一层过重，制造了大量中转文件**：`infrastructure/` 只被业务层调用，强行将运行时适配（`platform_runtime`、`provider_factory`、`health_runtime`、`system_runtime`、`sms_runtime`、`provider_test_runtime`）与业务编排拆开，只是为了满足“L3 不能调 L6”的教条，造成 4 层跳转与传话筒代码。
2. **按技术角色横切导致不同功能混放在同一目录**：`application/` 平铺了 22 个不同业务域的文件，`services/` 只有 2 个守护文件，`infrastructure/` 混放着 10 个数据库仓储与 6 个运行时文件；改一个业务功能需要跨越 4~5 个顶层目录。
3. **`core/` 职责不纯且残留数据库、插件基类与已不需要的桌面端切号功能**：
   - 数据库底座（`core/db.py`、`config_store`、`account_display`、`platform_accounts`、`proxy_pool`）、外部集成（`any2api_sync`）、废弃死文件（`provider_drivers.py`）仍混在 `core/`，且 `init_db()` 反向 seed 供应商；
   - 平台基类（`core/base_platform.py`）、平台注册表（`core/registry.py`）、平台专用执行器（`core/executors/` + `core/base_executor.py`）以及 5 类供给基类（`core/base_mailbox.py`、`base_sms.py`、`base_captcha.py`、`base_vision.py`、`proxy_providers.py`）散落在 `core/`，与 `platforms/`、`providers/` 割裂；
   - 不再需要本地桌面端状态检测与一键切号功能（`core/desktop_apps.py` 及 5 个平台的 `switch.py` / `switch_account` / `switch_desktop`）；
   - 插件层仍有 5 处直读 `core.config_store`（`providers/registry.py` 与 4 处 `platforms/*`）。

## What Changes

放弃“按顶层文件夹排 7 级楼梯”的教条，改为**按功能逻辑划分 4 大清晰分区**（方案 B + Base/Executors 全拆出 + 移除桌面端切号，详见 [layered-architecture-target.mmd](./layered-architecture-target.mmd)）：

- **保留集中式 `api/`**：保留顶层 `api/`（18 个 HTTP 路由 + `auth.py`），统一收口为只调用 `app/`。
- **拆掉 `infrastructure/` 与 `services/`，合并为按功能域分组的 `app/`**：
  - `app/accounts/`：账号管理、有效性检查、导入导出、Grok OAuth；
  - `app/tasks/`：任务编排、指令、日志、`task_handlers/`、`registration_followups`、后台轮询守护 `task_runtime.py`；
  - `app/platforms/`：平台列表、平台动作、`platform_runtime.py`；
  - `app/providers/`：供给定义与设置、代理、短信、`provider_factory.py`、`proxy_pool.py`（原 `core/proxy_pool.py`），合并吸收过薄的 `provider_test_runtime` / `sms_runtime`；
  - `app/system/`：配置、统计、健康检查、系统版本与开关、`lifecycle.py` + `lifecycle_worker.py`（后台守护）、`any2api_sync.py`（原 `core/any2api_sync.py`），合并吸收过薄的 `health_runtime` / `system_runtime`。
- **独立 `db/`，数据库相关代码独占一块且只受 `app/` 与 `main.py` 调用**：
  - 迁入原 `core/` 4 个数据库底座：`db/database.py`（13 张表 / `engine` / 纯 `init_db()`）、`db/config_store.py`、`db/account_display.py`、`db/platform_accounts.py`；
  - 归拢原 `infrastructure/` 全部 10 个 `*_repository.py` 到 `db/`；
  - 从 `init_db()` 剥离 `ProviderDefinitionsRepository().ensure_seeded()`，改由 `main.py` 启动 `lifespan` 显式按序编排。
- **彻底拆出 `core/` 中的全部基类与执行器，并整套删除本地桌面端切号功能**：
  - `providers/`：迁入 5 类基类至 `providers/<type>/base.py`（`mailbox`、`sms`、`captcha`、`vision`、`proxy`），`providers/registry.py:startup_all(autostart_solver: bool = False)` 由 `main.py` 传入开关，不再读 DB；
  - `platforms/`：迁入 `platforms/base.py`（`BasePlatform`、`RegisterConfig`、`OAuthWorker` + 轻量 `ProxyPoolProtocol`）、`platforms/registry.py` 与 `platforms/executors/`（含 `base.py`、`playwright.py`、`protocol.py`）；解除 4 处 `platforms/*` 对 `config_store` 的直读，改为由 `app/platforms/platform_runtime.py` 显式注入；
  - **整套移除本地桌面端切号与状态检测**：删除 `core/desktop_apps.py` 及 5 个平台的 `platforms/{chatgpt,cursor,kiro,trae,windsurf}/switch.py`，移除 `switch_desktop` / `switch_account` 能力定义与动作分发、后端 `desktop_app_state` 映射及前端 `Accounts.tsx` 中的桌面端状态展示；
  - `core/`：将 `Account` / `AccountStatus` 两个纯数据对象并入 `core/schemas.py`，将 `core/base_identity.py` 重命名为 `core/identity.py`，删除死文件 `core/provider_drivers.py`，使 `core/` 彻底零 DB、零业务、零插件、零 `base*.py`。
- **重写架构守护测试 `tests/test_architecture_layers.py`**：简化为 5 条直觉依赖底线，清零 `BASELINE_EXEMPTIONS`（0 条豁免），并禁止回流已废弃目录（`domain`、`application`、`infrastructure`、`services`）。

## Capabilities

### New Capabilities

<!-- 纯架构重组、模块归位与下线不需要的本地桌面端切号功能；已在 .openspec.yaml 中声明 skip_specs: true -->

### Modified Capabilities

<!-- 保持 13 张表结构、注册/账号/任务/供给核心 HTTP API 与插件能力不变；仅移除已确认废弃的桌面端切号动作与 desktop_app_state 展示 -->

## Impact

- **前置/配套关系**：直接承接已归档的 `refactor-layered-architecture` 与 `refactor/account-schema` 13 表结构；遵循 `AGENTS.md` clean-slate 政策，不保留任何旧目录兼容转发壳。
- **受影响范围**：`main.py`、`api/`、新建 `app/`（替代 `application/` + `services/` + `infrastructure/` 运行时）、新建 `db/`（替代 `core/db.py` 等 + `infrastructure/*_repository.py`）、`core/`、`platforms/`、`providers/`、`frontend/src/pages/Accounts.tsx`（清理 `desktop_app_state`）、`tests/`（含 `conftest.py` 与 `test_architecture_layers.py`）。
