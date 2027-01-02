# Tasks

## 1. 建立行为基线（在任何代码改动之前）

- [x] 1.1 新增 `tests/test_platform_actions_listing.py`，对 12 个平台逐个快照 `PlatformRuntime().list_actions()` 的 ID / 标签 / 参数 / `sync` 顺序并固化为断言；运行 `pytest tests/test_platform_actions_listing.py -v` 通过，确认与 `tests/test_api_platforms.py` 现有断言一致。
- [x] 1.2 新增 `tests/test_platform_action_results.py`，以 mock HTTP / 浏览器依赖的方式，对每个平台每个动作 ID 及其别名快照 `execute_action()` 的 `ok` / `data` / `error`，以及落库后的 `AccountCredentialModel` / `AccountOAuthCredentialModel` / `AccountSubscriptionModel` / `AccountModel.account_type`；运行 `pytest tests/test_platform_action_results.py -v` 通过。
- [x] 1.3 在 `tests/test_platform_action_results.py` 中补充 `PlatformRuntime().check_validity()` 的 `(valid, overview)` 快照（覆盖 `chatgpt` / `grok` / `github` / `windsurf` / `kiro` / `cursor`），并补充 `cursor` / `kiro` 状态动作生成的完整概览 dict 快照；运行该文件通过。

## 2. 新契约与环境对象

- [x] 2.1 新增 `platforms/operations.py`，定义 `PlatformEnvProtocol`、`CheckResult`、`ActionResult`、`ActionSpec`；验证 `python -c "import platforms.operations"` 无循环导入。
- [x] 2.2 新增 `app/platforms/platform_env.py`（`PlatformEnv`，`ExitStack` 懒加载 `log` / `get_config` / `get_config_all` / `set_config` / `proxy_pool` / `proxy` / `extra` / `get_captcha` / `solve_turnstile` / `get_executor`），让 `RegistrationEnv` 继承 `PlatformEnv`；在 `tests/test_registration_phone_callbacks.py` 旁新增 `tests/test_platform_env.py` 验证未请求时不创建执行器、退出时关闭已创建的执行器、Turnstile 按候选顺序回退；运行两份测试通过。

## 3. `BasePlatform` 瘦身

- [x] 3.1 在 `BasePlatform` 上加入 `actions: tuple[ActionSpec, ...] = ()`、按 `id` / `aliases` 分派的 `execute_action(action_id, account, params, env)` 与输出格式不变的 `get_platform_actions()`；将 `check_valid` 签名改为 `(account, env) -> CheckResult`，`refresh_lifecycle_tokens` / `refresh_and_sync_cpa` / `create_oauth_worker` 改为接收 `env`；删除 `capabilities` / `capability_overrides` / `_handle_capability` / 9 个 `_handle_*` / `get_last_check_overview` / `get_trial_url` / `get_quota` / `self.config` / `self._log_fn`；验证 `pytest tests/test_account_check_contract.py -v` 通过。
- [x] 3.2 删除 `platforms/capability_registry.py` 中未被任何平台引用的 `CapabilityRegistry` 类方法；若 `STANDARD_CAPABILITIES` 的标签 / 参数仍被平台 `ActionSpec` 复用则保留数据部分，否则整文件删除；用 `rg CapabilityRegistry` 确认无残留。

## 4. 迁移 `PlatformRuntime` 与调用方

- [x] 4.1 新增 `app/platforms/account_overview.py`（从 `_build_account_overview` 抽出平台无关骨架），`PlatformRuntime.check_validity()` 改为返回 `(CheckResult.valid, CheckResult.overview)`，`execute_action()` 改为按 `ActionResult.credentials` / `oauth_tokens` / `plan` / `overview` 落库，删除 `PERSISTED_ACTION_DATA_KEYS` / `STATEFUL_ACTION_IDS` / `CASHIER_URL_ACTION_IDS` / `_extract_action_url` 与 `cursor` / `kiro` 分支；保留 `NotImplementedError` 时 `{"error_type": "not_supported"}` 分支；运行 `pytest tests/test_api_account_checks.py tests/test_account_check_contract.py -v` 通过。
- [x] 4.2 更新 `app/system/lifecycle.py`、`app/tasks/task_handlers/account_check.py`、`app/tasks/task_handlers/platform_action.py` 适配新签名；运行 `pytest tests/test_validity_recovery.py -v` 通过。
- [x] 4.3 将 `app/tasks/task_handlers/register.py` 的 `_auto_followup_windsurf_payment()` 改为经 `PlatformRuntime().execute_action("windsurf", account_id, action_id, params)` 执行，`action_id` / `params` 构造与 `data` 合并进 `account.extra` 的逻辑逐字保留；运行 `pytest tests/test_windsurf_platform.py -v` 与注册 follow-up 相关测试通过。

## 5. 逐平台迁移（每迁一个跑一次基线）

- [x] 5.1 迁移 `anything` / `blink` / `cerebras` / `trae`：`check_valid(account, env)`、`actions` 类属性（保留现状全部别名）、handler 返回 `ActionResult`；运行 `pytest tests/test_platform_action_results.py -k "anything or blink or cerebras or trae" -v` 与基线快照一致。
- [x] 5.2 迁移 `cursor` / `kiro`：`actions`、`ActionResult`，把 `usage_models` / `breakdowns` 概览分支迁入各自 handler 并调用 `build_account_overview()` 骨架后填入 `overview`；运行 `pytest tests/test_platform_action_results.py -k "cursor or kiro" -v`，完整概览 dict 与基线一致。
- [x] 5.3 迁移 `windsurf`：`capabilities` + `capability_overrides` + `_handle_*` 改为 `actions`（`generate_trial_link` / `payment_link` / `payment_link_browser` / `query_state` / `check_trial` / `generate_link` / `generate_link_browser` 的标签与参数不变），`_handle_generate_link*` 的 Turnstile 改用 `env.solve_turnstile`，删除未被调用的 `get_quota`；运行 `pytest tests/test_windsurf_platform.py tests/test_platform_action_results.py -k windsurf -v` 通过。
- [x] 5.4 迁移 `chatgpt`：`check_valid(account, env)` 改用 `env.proxy_pool`，`actions` 替换 `capabilities` 与 `_handle_query_state` / `_handle_refresh_token` / `_handle_generate_link`，`on_registered` / `export_cpa` 签名不变，`refresh_lifecycle_tokens` / `refresh_and_sync_cpa` 接收 `env`；运行 `pytest tests/test_validity_recovery.py tests/test_platform_action_results.py -k chatgpt -v` 通过。
- [x] 5.5 迁移 `grok` / `github` / `openblocklabs` / `tavily`：仅 `check_valid(account, env) -> CheckResult`，删除 `get_last_check_overview`；运行 `pytest tests/test_grok_account_status.py tests/test_github_registration.py tests/test_platform_action_results.py -k "grok or github or openblocklabs or tavily" -v` 通过。

## 6. 收尾与全量验证

- [x] 6.1 用 `rg "get_last_check_overview|_handle_capability|_handle_query_state|capability_overrides|PERSISTED_ACTION_DATA_KEYS|STATEFUL_ACTION_IDS|CASHIER_URL_ACTION_IDS"` 确认全仓无残留，并更新受影响的测试文件（`test_account_check_contract.py` / `test_api_account_checks.py` / `test_api_platforms.py` / `test_validity_recovery.py` / `test_windsurf_platform.py` / `test_grok_account_status.py` / `test_github_registration.py`）至新签名。
- [x] 6.2 运行完整 `pytest`、`cd frontend && npm run lint`、`npm run build`，全部通过；更新 `docs/platforms-architecture-target.mmd` 的 `BASE` / `CAPS` / `OPERATIONS` / `RUNTIME` 节点以反映无状态契约与 `PlatformEnv`。
