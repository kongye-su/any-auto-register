# Tasks

> 说明：本任务直接承接已归档的 `refactor-layered-architecture` 与 `refactor/account-schema` 13 表结构，按 **方案 B + Base/Executors 全拆出 + 移除桌面端切号** 落地（目标架构见 [layered-architecture-target.mmd](./layered-architecture-target.mmd)）。建议按以下 4 个阶段分批验证与本地提交。

## 1. 移除桌面端切号、拆分插件基类/执行器/注册表并消除插件层 DB 直读

- [x] 1.1 整套移除本地桌面端切号与状态检测功能：删除 `core/desktop_apps.py` 及 5 个平台的 `platforms/{chatgpt,cursor,kiro,trae,windsurf}/switch.py`；清理 `core/capability_registry.py`、`core/base_platform.py`、5 个平台 `plugin.py`、`infrastructure/platform_runtime.py` 与 `frontend/src/pages/Accounts.tsx` 中的 `switch_account` / `switch_desktop` / `desktop_app_state` 引用及对应旧测试
- [x] 1.2 净化 `core/` 数据与工具命名：将纯数据对象 `Account` / `AccountStatus` 从 `core/base_platform.py` 移至 `core/schemas.py`，将 `core/base_identity.py` 重命名为 `core/identity.py`，删除已废弃死文件 `core/provider_drivers.py`
- [x] 1.3 将 5 类供给基类迁入对应 `providers/<type>/base.py`（`mailbox`、`sms`、`captcha`、`vision`、`proxy`），更新 `providers/registry.py`（跳过 `*.base` 扫描，且 `startup_all(autostart_solver: bool = False)` 由 `main.py` 传参不再直读 `config_store`）及全仓导入，验证供给相关 `pytest` 通过
- [x] 1.4 将 `core/base_platform.py`（`BasePlatform`、`RegisterConfig`、`OAuthWorker` + 轻量 `ProxyPoolProtocol`）迁至 `platforms/base.py`，将 `core/registry.py` 迁至 `platforms/registry.py`，将 `core/executors/` 与 `core/base_executor.py` 迁至 `platforms/executors/`（含 `base.py`）；解除 4 处 `platforms/*`（`chatgpt/cpa_upload.py`、`chatgpt/plugin.py`、`github/browser_register.py`、`grok/protocol_mailbox.py`）对 `config_store` 的直读改为参数/回调注入，更新 12 个 `platforms/*/plugin.py` 与全仓导入后删除旧文件，验证平台与注册相关 `pytest` 通过

## 2. 建立独立顶层 `db/`，集中全部数据库代码并解耦 `init_db()`

- [x] 2.1 新建顶层 `db/` 目录，将原 `core/` 4 个数据库底座（`core/db.py` → `db/database.py`、`config_store.py`、`account_display.py`、`platform_accounts.py`）与原 `infrastructure/` 全部 10 个 `*_repository.py` 一并迁入 `db/`，同步更新 `tests/conftest.py`、全仓源码与测试导入（含字符串 monkeypatch/patch 路径）并清理旧文件
- [x] 2.2 从 `db/database.py:init_db()` 中移除 `ProviderDefinitionsRepository().ensure_seeded()` 反向导入，改为在 `main.py` 启动 `lifespan` 中显式按序执行「`init_db()` → `ProviderDefinitionsRepository().ensure_seeded()` → `load_all()` / `load_providers()` → `startup_all(autostart)`」，验证 `pytest tests/test_account_schema.py tests/test_account_refactor_contract.py tests/test_provider_settings_startup.py tests/test_provider_field_defaults.py` 通过

## 3. 拆掉 `infrastructure/` 与 `services/`，重组为按功能域分组的 `app/`

- [x] 3.1 新建按功能域分组的 `app/`（`app/accounts/`、`app/tasks/`、`app/platforms/`、`app/providers/`、`app/system/`），将原 `application/`、原 `services/` 两个守护（`task_runtime.py` → `app/tasks/`，`lifecycle_worker.py` → `app/system/`）、原 `infrastructure/` 剩余运行时与工厂（`platform_runtime.py` → `app/platforms/`，`provider_factory.py` → `app/providers/`，过薄的 `health_runtime`/`system_runtime`/`sms_runtime`/`provider_test_runtime` 合并进对应功能模块）以及 `core/proxy_pool.py`（→ `app/providers/`）、`core/any2api_sync.py`（→ `app/system/`）全部归位
- [x] 3.2 更新 `main.py`、`api/`（18 个路由与 `auth.py` 全部指向 `app/`）及所有测试导入与 monkeypatch 路径，彻底删除已清空的 `application/`、`infrastructure/`、`services/` 顶层目录，验证全量 `pytest` 通过

## 4. 简化架构守护规则与全仓终验

- [x] 4.1 重写 `tests/test_architecture_layers.py`：切换为 5 条功能逻辑边界规则（`api` / `app` / `db` / `platforms` / `providers` / `core`，其中 `platforms -> providers` 限定仅可导入 `providers.<type>.base` 契约），清空 `BASELINE_EXEMPTIONS`（0 豁免），并禁止回流 `domain`/`application`/`infrastructure`/`services`
- [x] 4.2 执行全量 `pytest`、`cd frontend && npm.cmd run lint && npm.cmd run build`、`codegraph sync` 与 `codegraph cycles`，确认全仓 0 跨层违规、0 豁免、0 循环依赖且前后端全部通过

## Workflow follow-up

- 全部完成后确认 [layered-architecture-target.mmd](./layered-architecture-target.mmd) 与实际代码完全一致，并使用 `openspec archive refactor-db-and-platform-registry` 归档本次变更。
