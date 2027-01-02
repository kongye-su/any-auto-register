# Proposal

## Why

账号操作层（`check_valid` / `execute_action` / 生命周期钩子）和旧注册编排有同样的结构性问题：`BasePlatform` 同时持有注册配置、邮箱、日志函数和上一次检查的概览，平台实例因此带状态且不线程安全；`app/platforms/platform_runtime.py` 靠 22 个大小写混杂的字典键名猜测哪些字段要写回凭证表，并硬编码 `cursor` / `kiro` 的概览拼装分支；`capabilities` + `capability_overrides` + `_handle_*` 模板方法与各平台直接覆盖 `get_platform_actions()` / `execute_action()` 形成双轨。本变更只精简这套编排，不改变任何对外行为。

## What Changes

- **BREAKING：平台实例无状态化**：新增 `app/platforms/platform_env.py`（`PlatformEnv`），账号检查、动作执行与生命周期钩子统一从 `env` 获取代理池、日志、配置与验证码/Turnstile 能力；`BasePlatform` 不再持有 `self.config` / `self._log_fn` / `self._last_check_overview`，`RegisterConfig` 中面向账号操作的回调注入随之移除。
- **BREAKING：`check_valid` 返回结构化 `CheckResult`**：`check_valid(account, env) -> CheckResult(valid, overview)`，平台在返回值中直接给出概览，删除 `get_last_check_overview()` 这一实例状态偷渡。
- **BREAKING：动作声明与分派单一来源**：每个平台只保留一份动作定义（ID、标签、参数、是否同步、别名、处理函数），列表接口与执行分派都从这份定义读取；删除 `capabilities` / `capability_overrides` / `_handle_capability` 及 9 个 `_handle_*` 模板方法。
- **BREAKING：动作结果结构化**：`execute_action` 返回 `ActionResult(ok, data, error, credentials, oauth_tokens, plan, overview)`，由平台明确声明要写回的凭证、OAuth 令牌、订阅计划和账号概览；`platform_runtime.py` 不再按字典键名猜测，也不再包含平台专属分支。
- **保留全部外部可见行为**：动作 ID、历史别名、标签、参数 schema、`sync` 标志、返回 `data` 的形状、凭证落库目标表、订阅计划更新、账号概览内容与错误文案均与现状一致。详见 `specs/platform-account-operations/spec.md`。
- **与注册编排变更的衔接**：本变更在 `simplify-platform-registration-orchestration` 之后实施；`RegistrationEnv` 继承 `PlatformEnv`，两者共享 `ExitStack` 资源托管。

## Capabilities

### New Capabilities

- `platform-account-operations`: 定义无状态平台的账号检查、动作声明与执行、凭证落库、订阅与概览更新，以及生命周期钩子契约，并以"行为与重构前一致"为硬性约束。

### Modified Capabilities

<!-- 无现有 spec 的行为需求发生变化 -->

## Impact

- **新增模块**：`app/platforms/platform_env.py`、`platforms/operations.py`（`PlatformEnvProtocol`、`CheckResult`、`ActionResult`、`ActionSpec`）
- **重构模块**：`platforms/base.py`、`platforms/capability_registry.py`（仅保留标签与参数 schema 的数据定义，删除类方法分派）、`app/platforms/platform_runtime.py`、`app/tasks/task_handlers/register.py`（`_auto_followup_windsurf_payment` 改为经 `PlatformRuntime` 执行动作）
- **平台插件**：12 个 `platforms/*/plugin.py` 的 `check_valid`、动作定义与执行、生命周期钩子
- **调用方**：`app/accounts/account_checks.py`、`app/system/lifecycle.py`、`app/tasks/task_handlers/account_check.py`、`app/tasks/task_handlers/platform_action.py`
- **测试**：`tests/test_account_check_contract.py`、`tests/test_api_account_checks.py`、`tests/test_api_platforms.py`、`tests/test_validity_recovery.py`、`tests/test_windsurf_platform.py`、`tests/test_grok_account_status.py`、`tests/test_github_registration.py`，并新增 `tests/test_platform_action_results.py`
- **HTTP API / 前端 / 数据库**：无契约变更
