# Design

> 本文档随逐表评审实时更新。当前进度：
> - [x] `account_overviews`（已评审并拆解为 `accounts` + `account_states` + `account_subscriptions`）
> - [x] `account_credentials`（已评审定稿：`1:0..1` 非 OAuth 凭据 + 内置凭证状态）
> - [x] `account_oauth_credentials`（已评审定稿：`1:0..1` 统一全平台 OAuth 凭据 + 内置 OAuth 状态）
> - [x] `provider_accounts` + `provider_resources`（已评审定稿：合并为 `account_provider_resources`）
> - [x] `platform_capability_overrides`（已评审定稿：删除，回归各平台插件类声明）

## Context

详见 [proposal.md](./proposal.md)。系统处于发版前重构期，不保留旧表迁移与向后兼容代码，可直接面向目标表结构重建 SQLite Schema 与仓储层。

## Goals / Non-Goals

**Goals:**
- 消除账号域的过度拆表、冗余字段与写放大问题。
- 彻底解耦“账号状态”、“订阅状态”、“凭据状态”三个正交维度。
- 明确分离“账号基础信息（所有账号共有）”与“账号登录凭据（仅 `with_credentials` 类账号持有）”。
- 支持两类独立检测机制：账号登录检测（`account_checked_at`）与凭据检测（`credential_checked_at`）。

**Non-Goals:**
- 不提供旧 SQLite 数据的平滑迁移脚本或兼容别名。
- 不改动 Provider 配置域、任务队列域和代理池表的现有职责（仅更新其与账号表的关联说明）。

## Decisions

### Decision 1：撤销 `account_overviews`，将「静态账号档案」「账号检测状态」「订阅信息」拆为按需落行的 3 张表
- **`accounts`（静态账号档案，所有账号都有，不绑定状态与检测）**：
  - 字段：`id`、`platform` (`IDX`)、`email` (`IDX` 本地登记邮箱)、`password`、`account_type` (`IDX`: `account_only | with_credentials`)、`extra_json`（仅存平台特有且运行期读取的属性，如 `user_id`、Trae/ChatGPT `region`、Anything `organization_id`/`project_group_id`、Blink `workspace_id`/`workspace_slug`、Kiro `oauth_provider`）、`created_at`。
  - 账号注册后如果不再检测/不动它，只需要维护 `accounts` 这一条静态记录，不强迫写入默认状态或检测时间。
- **`account_states`（账号检测与状态表，`1:0..1`，未检测则无记录）**：
  - 字段：`account_id` (`PK, FK -> accounts.id`)、`account_status` (`IDX`: `valid | invalid | banned | locked`)、`actual_email`（替代原 `remote_email`，检测时拉取到的平台实际邮箱，可能因人为改绑与本地 `email` 不一致）、`checked_at`（最近一次账号登录检测时间）、`check_error`（最近一次检测失败原因，检测成功时清空）、`updated_at`。
  - 只表达账号本体状态，不被凭据过期覆盖；查询“未检测账号”即 `account_states` 中无记录（`LEFT JOIN ... IS NULL`）。
- **`account_subscriptions`（独立订阅表，`1:0..1`，无订阅则无记录）**：
  - 字段：`account_id` (`PK, FK -> accounts.id`)、`subscription_status` (`IDX`: `free | trial | subscribed | expired`，不含 `invalid`)、`subscription_plan` (`IDX`)、`expires_at`（订阅/试用到期时间，替代原未使用的 `trial_end_time`）、`usage_json`（仅保留实际展示读取的用量快照：`chatgpt_usage`、`remaining_credits`、`usage_total`、`plan_credits`、`days_until_reset`、`next_reset_at`、`usage_models`、`usage_breakdowns`、`quota_note`）、`updated_at`。
  - 删除 `cashier_url` 持久化列（支付/收银台链接为短时效链接，仅在注册任务结果或平台动作返回值中即时返回，不再落库）。
- **两类检测拆分**：
  - 账号登录检测：使用账号信息登录验证，结果写入 `account_states`（以及如有订阅信息则更新 `account_subscriptions`）。
  - 凭据检测：使用登录凭据请求接口验证，结果写入凭据表（`credential_checked_at` 与凭据状态/检测字段）。
- **彻底删除 35+ 个无用/镜像/历史字段**：不再落库顶层列镜像、`legacy_extra`、`previous_lifecycle_status`、以及只写未读的平台原始快照和运行期桌面状态。

### Decision 2：`account_credentials` 与 `account_oauth_credentials` 均收敛为 `1:0..1`，各自维护独立状态
- **三个独立检测状态**：账号状态（`account_states.account_status`）、凭证状态（`account_credentials.status`）、OAuth 状态（`account_oauth_credentials.status`），三者互不覆盖（外加订阅状态 `account_subscriptions.subscription_status`）。
- **`account_credentials`（`1:0..1`，仅存 `with_credentials` 账号的非 OAuth 凭据）**：
  - 删除 `id`、`scope`、`provider_name`、`credential_type`、`key`、`value`、`is_primary`、`source`、`metadata_json`、`created_at` 及重复存储的 `legacy_token`。
  - 字段：`account_id` (`PK, FK -> accounts.id`)、`data_json`（统一 `snake_case` KV，如 `sso`/`sso_rw`/`session_token`/`cookies`/`session_cookie`/`wos_session`/`token`/`api_key`）、`status` (`IDX`, 可空：`valid | expired | invalid`)、`checked_at`、`check_error`、`updated_at`。
  - 非敏感业务 ID（ChatGPT `workspace_id`、Windsurf `account_id`/`org_id`）归入 `accounts.extra_json`。
- **`account_oauth_credentials`（`1:0..1`，统一收口全平台 OAuth 凭据）**：
  - 删除冗余的 `id`、`platform`、`created_at`、`updated_at`（更新语义已由 `last_refresh_at` 与 `checked_at` 完整覆盖），直接以 `account_id` 为主键兼外键。
  - 字段：`account_id` (`PK, FK -> accounts.id`)、`access_token`、`refresh_token`、`expires_at` (`IDX`)、`last_refresh_at`、`extra_json`（少数平台扩展：`id_token`/`client_id`/`client_secret`/`firebase_refresh_token`）、`status` (`IDX`, 可空：`valid | expired | invalid`)、`checked_at`、`check_error`。
  - Grok、ChatGPT、Kiro、Blink、Anything 的 OAuth 凭据全部统一落在此表。
- 下一步将审阅 `provider_accounts`、`provider_resources`，结果实时同步至 [er-diagram.mmd](./er-diagram.mmd)。

### Decision 3：将 `provider_accounts` 与 `provider_resources` 合并为 `account_provider_resources`
- 删除原两张表（原共 21 列）中所有重复及零读取字段：`login_identifier`、`resource_type`、`display_name`、两份 `metadata_json`、两份 `created_at`/`updated_at`、以及各自冗余的 `provider_type`/`provider_name`。
- 合并为单表 **`account_provider_resources`**（`1:0..N`，仅绑定了外部 Provider 资源如验证邮箱/手机号时才落行，无则不落行）：
  - 字段：`id` (`PK`)、`account_id` (`FK -> accounts.id`, `IDX`)、`provider_type` (`IDX`)、`provider_key` (`IDX`，对齐 `provider_definitions.provider_key`)、`resource_id`、`resource_value`、`credentials_json`（仅存该资源独有凭据如 DuckMail/MoeMail/LocalMS，不再重复抄录 `provider_settings` 全局配置）。
  - 保留 `provider_type` 以支持未来除 `mailbox` 外挂载其他 Provider 资源（如 SMS 手机号）。

### Decision 4：删除 `platform_capability_overrides` 表，平台能力回归代码声明
- 平台支持的执行器、身份模式、OAuth 登录商和动作能力由各平台插件代码本身决定，不再通过 DB 覆写表维护。
- 实施时需为当前缺失类属性声明的 6 个平台（`anything`、`blink`、`cerebras`、`openblocklabs`、`tavily`、`trae`）补全 `supported_executors`、`supported_identity_modes`、`supported_oauth_providers`、`capabilities`，并移除 `PlatformCapabilityOverrideModel`、`infrastructure/platform_caps_repository.py`、`application/platform_capabilities.py`、`api/platform_capabilities.py` 及前端“高级：平台能力”覆写界面。

### Decision 5：`provider_definitions` 与 `provider_settings` 精简外键、认证字段并接入动态代理
- 删除 `provider_definitions.enabled`、`provider_definitions.auth_modes_json`、`provider_definitions.default_auth_mode` 与 `provider_settings.auth_mode`（所有已注册定义默认可用；运行期代码直接按填写的凭据字段自动选择认证方式）。
- `provider_settings` 改为以 `definition_id`（`PK, FK -> provider_definitions.id`, `ON DELETE CASCADE`）建立物理 `1:0..1` 外键关联，删除重复的 `id`、`provider_type`、`provider_key`（以及空置的 `metadata_json`）。
- 保留 `provider_settings.config_json` 与 `provider_settings.auth_json` 分离存储，并补齐 `_BUILTIN_DEFINITIONS` 中遗漏 `"category": "auth"` 标记的认证字段，确保所有敏感凭据统一落入 `auth_json`：
  - `yescaptcha_api`：`yescaptcha_key`
  - `twocaptcha_api`：`twocaptcha_key`
  - `sms_activate_api`：`sms_activate_api_key`
  - `api_extract`：`proxy_username`、`proxy_password`
- 接入已实现的两个动态代理 Provider（`api_extract`、`rotating_gateway`）：在 `/config/options`、`/provider-settings/test` 和前端设置页完整暴露 `proxy` 类配置。

### Decision 6：删除 `proxies.region` 及按地区筛选代理能力
- 删除 `ProxyModel.region` 列，并同步清理 `core/proxy_pool.py`（`ProxyPool.get_next` 移除 `region` 参数与过滤）、`domain/proxies.py`、`infrastructure/proxies_repository.py`、`application/proxies.py`、`api/proxies.py`、`api/stats.py`、`platforms/chatgpt/plugin.py`（不再按 `region` 取代理）以及前端 `Proxies.tsx` 的地区输入框与表格列。

## Database ER Diagram（实时演进稿）

已单独拆出维护，便于用 Mermaid 插件预览和实时对比：[er-diagram.mmd](./er-diagram.mmd)

## Risks / Trade-offs

- **账号状态与凭据状态解耦后，旧的 `check_valid` 逻辑需要明确拆分** → 后续在 `specs` 与 `tasks` 中把现有平台插件的检测接口拆分为“凭据检测”与“账号登录检测”，避免混写两类状态。
- **JSON 字段拆分粒度** → 当前在 `accounts` 上拆为 `subscription_json` / `profile_json` / `summary_json` 三个语义清晰的分桶；后续评审完其余 4 张表后可再统一评估是否精简合并。
