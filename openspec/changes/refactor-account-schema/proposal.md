# Proposal

## Why

当前账号域拆分了 6 张表（`accounts`、`account_overviews`、`account_credentials`、`account_oauth_credentials`、`provider_accounts`、`provider_resources`），存在严重新增/更新写放大（全删全插）、状态维度耦合（`lifecycle_status` 与 `validity_status` 混用 `invalid`）、列表/统计绕过索引在内存过滤，以及账号信息与登录凭据职责不清等问题。当前处于发版前重构阶段，无需向后兼容，需要按清晰边界重新设计账号域数据模型与读写链路。

## What Changes

- **BREAKING** 重构 `accounts` 为纯静态账号档案（7 列：`id`、`platform`、`email`、`password`、`account_type`、`extra_json`、`created_at`），引入 `account_type`（`account_only | with_credentials`）显式区分仅保留账号信息与保留登录凭据两类账号；非全平台共有属性（`user_id`、`region`、`organization_id`、`workspace_id`、`oauth_provider` 等）统一收口至 `extra_json`。
- **BREAKING** 撤销 `account_overviews`，将其拆解为两张按需落行的 `1:0..1` 子表，彻底解耦状态并裁剪掉 35+ 个只写不读/镜像/历史字段：
  - **`account_states`**（未执行过账号登录检测则不落行）：`account_status`（`valid | invalid | banned | locked`）、`actual_email`（替代原 `remote_email`）、`checked_at`、`check_error`、`updated_at`。
  - **`account_subscriptions`**（无订阅数据则不落行）：`subscription_status`（`free | trial | subscribed | expired`，移出 `invalid`）、`subscription_plan`、`expires_at`（替代原 `trial_end_time`）、`usage_json`（仅保留实际展示读取的用量快照）、`updated_at`（删除短时效的 `cashier_url` 持久化）。
- **BREAKING** 重构凭据存储为两张职责清晰的 `1:0..1` 表，各自独立维护检测状态（形成 **账号状态 / 凭证状态 / OAuth 状态** 三套正交检测状态）：
  - **`account_credentials`**（仅 `with_credentials` 账号的非 OAuth 凭据）：废除 EAV 多行存储，删除 `id`/`scope`/`provider_name`/`credential_type`/`key`/`value`/`is_primary`/`source`/`metadata_json`/`created_at` 与重复 `legacy_token`，收敛为 `account_id` + `data_json` + `status` + `checked_at` + `check_error` + `updated_at`。
  - **`account_oauth_credentials`**（统一收口 Grok/ChatGPT/Kiro/Blink/Anything 全平台 OAuth 凭据）：删除冗余 `id`/`platform`/`created_at`/`updated_at`，收敛为 `account_id` + `access_token` + `refresh_token` + `expires_at` + `last_refresh_at` + `extra_json` + `status` + `checked_at` + `check_error`。
- **BREAKING** 将 `provider_accounts` 与 `provider_resources` 合并精简为单表 **`account_provider_resources`**（`1:0..N`，7 列，对齐 `provider_definitions` 的 `provider_type` + `provider_key`），删除全部重复及零读取列，且仅存资源独有凭据。
- **BREAKING** 删除 `platform_capability_overrides` 表及其覆写 API/设置页，平台能力统一由各平台插件类的 `supported_*` / `capabilities` 属性声明，并补齐 6 个缺失类声明的平台。
- **BREAKING** 精简 `provider_definitions` 与 `provider_settings`：删除 `provider_definitions.enabled` / `auth_modes_json` / `default_auth_mode` 和 `provider_settings.auth_mode` / 冗余列，`provider_settings` 改用 `definition_id` 物理外键关联 `provider_definitions`，并正式将后端已实现的两个动态代理（`api_extract`、`rotating_gateway`）接入配置接口与前端设置页。
- **BREAKING** 删除 `proxies.region` 字段及按地区筛选代理的能力（同步清理代理 API、代理池、ChatGPT 检测调用及前端代理页）。

## Capabilities

### New Capabilities

- `account-data-model`: 账号信息、订阅状态、双模式账号分类、账号/凭据分离存储与双类检测模型的数据结构与读写契约。

### Modified Capabilities

<!-- 项目当前尚无既有 openspec/specs/ 基线，后续随评审补齐。 -->

## Impact

- 数据库模型与初始化：`core/db.py`
- 账号读写与组装层：`core/account_graph.py`、`core/platform_accounts.py`、`core/account_display.py`、`infrastructure/accounts_repository.py`、`infrastructure/account_oauth_repository.py`
- 业务与接口层：`domain/accounts.py`、`application/accounts.py`、`application/account_checks.py`、`application/account_exports.py`、`application/account_imports.py`、`application/grok_oauth.py`、`application/tasks.py`、`api/accounts.py`、`api/stats.py`、`core/lifecycle.py`、`core/scheduler.py`、`infrastructure/platform_runtime.py`
- 前端展示与编辑：`frontend/src/pages/Accounts.tsx`
