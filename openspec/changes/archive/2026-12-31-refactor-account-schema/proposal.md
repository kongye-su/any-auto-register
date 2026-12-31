# Proposal

## Why

当前账号域拆分了 6 张表（`accounts`、`account_overviews`、`account_credentials`、`account_oauth_credentials`、`provider_accounts`、`provider_resources`），存在严重新增/更新写放大（全删全插）、状态维度耦合（`lifecycle_status` 与 `validity_status` 混用 `invalid`）、列表/统计绕过索引在内存过滤，以及账号信息与登录凭据职责不清等问题。当前处于发版前重构阶段，无需向后兼容，需要按清晰边界重新设计账号域数据模型与读写链路。

## What Changes

- **BREAKING** 重构 `accounts` 为纯静态账号档案（7 列：`id`、`platform`、`email`、`password`、`account_type`、`extra_json`、`created_at`），引入 `account_type`（`account_only | with_credentials`）显式区分仅保留账号信息与保留登录凭据两类账号；非全平台共有属性（`user_id`、`region`、`organization_id`、`workspace_id`、`oauth_provider` 等）统一收口至 `extra_json`。
- **BREAKING** 撤销 `account_overviews`，将其拆解为两张按需落行的 `1:0..1` 子表，彻底解耦状态并裁剪掉 35+ 个只写不读/镜像/历史字段：
  - **`account_states`**（未执行过账号登录检测则不落行）：`account_status`（`valid | invalid | banned | locked`）、`actual_email`（替代原 `remote_email`）、`checked_at`、`check_error`、`updated_at`。
  - **`account_subscriptions`**（无订阅数据则不落行）：`subscription_status`（`free | trial | subscribed | expired`，移出 `invalid`）、`subscription_plan`、`expires_at`（替代原 `trial_end_time`）、`usage_json`（仅保留实际展示读取的用量快照）、`updated_at`（删除短时效的 `cashier_url` 持久化）。
- **BREAKING** 重构凭据存储为两张职责清晰的 `1:0..1` 表，各自独立维护检测状态字段（形成 **账号状态 / 凭证状态 / OAuth 状态** 三套正交状态模型）：
  - **`account_credentials`**（仅 `with_credentials` 账号的非 OAuth 凭据）：废除 EAV 多行存储，删除 `id`/`scope`/`provider_name`/`credential_type`/`key`/`value`/`is_primary`/`source`/`metadata_json`/`created_at` 与重复 `legacy_token`，收敛为 `account_id` + `data_json` + `status` + `checked_at` + `check_error` + `updated_at`。
  - **`account_oauth_credentials`**（统一收口 Grok/ChatGPT/Kiro/Blink/Anything 全平台 OAuth 凭据）：删除冗余 `id`/`platform`/`created_at`/`updated_at`，收敛为 `account_id` + `access_token` + `refresh_token` + `expires_at` + `last_refresh_at` + `extra_json` + `status` + `checked_at` + `check_error`。
- **BREAKING** 将 `provider_accounts` 与 `provider_resources` 合并精简为单表 **`account_provider_resources`**（`1:0..N`，7 列，对齐 `provider_definitions` 的 `provider_type` + `provider_key`），删除全部重复及零读取列，且仅存资源独有凭据。
- **BREAKING** 删除 `platform_capability_overrides` 表及其覆写 API/设置页，平台能力统一由各平台插件类的 `supported_*` / `capabilities` 属性声明，并补齐 6 个缺失类声明的平台。
- **BREAKING** 精简 `provider_definitions` 与 `provider_settings`：删除 `provider_definitions.enabled` / `auth_modes_json` / `default_auth_mode` 和 `provider_settings.auth_mode` / 冗余列，`provider_settings` 改用 `definition_id` 物理外键关联 `provider_definitions`（`ON DELETE CASCADE`），并补齐内置认证字段的 `category: "auth"` 归类（注：原草案提及的通用动态代理 `api_extract` / `rotating_gateway` 已在后续 `refine-providers` 变更中正式移除，不纳入本变更范围）。
- **BREAKING** 删除 `proxies.region` 字段及按地区筛选代理的能力（同步清理代理 API、代理池、ChatGPT 检测调用及前端代理页）。

## Capabilities

### New Capabilities

- `account-data-model`: 账号静态档案、订阅状态、双模式账号分类、账号/凭据/OAuth 正交状态存储、外部 Provider 资源绑定、插件类平台能力声明、Provider 定义外键关联与无地区筛选代理池的数据结构与读写契约。

### Modified Capabilities

<!-- 无既有 spec 修改；通用动态代理的移除由 `proxy-provider-removal` 独立规范约束。 -->

## Impact

- 数据库模型与仓储层：`db/database.py`、`db/account_display.py`、`db/platform_accounts.py`、`db/accounts_repository.py`、`db/account_oauth_repository.py`、`db/provider_definitions_repository.py`、`db/provider_settings_repository.py`、`db/proxies_repository.py`
- 应用与接口层：`core/schemas.py`、`app/accounts/accounts.py`、`app/accounts/account_checks.py`、`app/accounts/account_exports.py`、`app/accounts/account_imports.py`、`app/accounts/grok_oauth.py`、`app/providers/provider_definitions.py`、`app/providers/provider_settings.py`、`app/providers/proxies.py`、`app/providers/proxy_pool.py`、`app/platforms/platform_runtime.py`、`app/system/lifecycle.py`、`app/tasks/task_handlers/account_check.py`、`api/accounts.py`、`api/provider_definitions.py`、`api/provider_settings.py`、`api/proxies.py`、`api/stats.py`
- 平台插件：`platforms/base.py`、`platforms/{anything,blink,cerebras,openblocklabs,tavily,trae}/plugin.py`、`platforms/chatgpt/plugin.py`
- 前端展示与设置：`frontend/src/pages/Accounts.tsx`、`frontend/src/pages/Proxies.tsx`、`frontend/src/pages/Settings.tsx`、`frontend/src/components/settings/AdvancedSettings.tsx`、`frontend/src/components/settings/ProviderCards.tsx`
