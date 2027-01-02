# Design

## Context

参见 `proposal.md` 的动机。本变更在 `simplify-platform-registration-orchestration` 之后实施，复用它引入的 `RegistrationEnv` / `ExitStack` 资源托管方式。

当前账号操作层的现状（实施时以此为准，不得改变）：
- `app/platforms/platform_runtime.py`：`check_validity()` 实例化平台后调用 `check_valid(account)` 并用 `getattr(plugin, "get_last_check_overview")` 事后捞概览；`execute_action()` 根据 `PERSISTED_ACTION_DATA_KEYS` 中的键名把 `data` 拆分到 `AccountOAuthCredentialModel` / `AccountCredentialModel`，根据 `STATEFUL_ACTION_IDS` 决定是否调用 `_build_account_overview()`，根据 `CASHIER_URL_ACTION_IDS` 与 `_extract_action_url()` 提取收银台链接；`_build_account_overview()` 内含 `cursor` / `kiro` 专属分支。
- `platforms/base.py`：`capabilities` + `capability_overrides` + `_handle_capability()` + 9 个 `_handle_*` 模板方法；`get_platform_actions()` 默认由 `CapabilityRegistry` 生成。
- 平台插件存在三种风格：`windsurf` / `chatgpt` 用 `capabilities` + `_handle_*`；`anything` / `blink` / `cerebras` / `cursor` / `kiro` / `trae` 直接覆盖 `get_platform_actions()` 与 `execute_action()`；`github` / `grok` 无动作。
- 动作 ID 存在历史别名，且被外部调用方依赖：`app/tasks/task_handlers/register.py` 直接调用 `payment_link_browser` / `payment_link`；前端写死 `create_api_key`；`cursor` 同时接受 `get_user_info` / `get_account_state` / `query_state`；`anything` 同时接受 `generate_checkout_link` / `payment_link` / `get_cashier_url`。

## Goals / Non-Goals

**Goals:**
- 平台实例无状态：`check_valid` 返回 `CheckResult`，动作与生命周期钩子从 `PlatformEnv` 取依赖。
- 动作声明单一来源：ID、标签、参数、`sync`、别名、handler 定义一次，列表与分派共用。
- `ActionResult` 结构化声明落库意图，`platform_runtime.py` 退回平台无关的通用编排。
- 删除 `capabilities` / `capability_overrides` / `_handle_*` 双轨与 `capability_registry.py` 的类方法分派。
- 全部外部可见行为与重构前一致，并由基线测试锁定。

**Non-Goals:**
- 不统一或重命名动作 ID，不删除任何历史别名。
- 不修改 HTTP API 契约、响应模型、前端页面或数据库表结构。
- 不改变凭证落库的键名大小写（`accessToken` / `refreshToken` 等驼峰键继续写入 `AccountCredentialModel`，蛇形 OAuth 键继续写入 `AccountOAuthCredentialModel`）。
- 不改动 `app/providers`、`core`、`db` 层。

## Decisions

### 1. 先锁定基线，再动代码
- **决策**：实施第一步是在当前代码上新增 `tests/test_platform_action_results.py` 与 `tests/test_platform_actions_listing.py`，以真实平台类 + mock 的 HTTP/浏览器依赖，逐平台快照以下内容并固化为断言：`list_actions()` 返回的 ID / 标签 / 参数 / `sync` 顺序；每个 ID 及其别名调用后的 `ok` / `data` / `error`；`execute_action()` 落库后的 `AccountCredentialModel` / `AccountOAuthCredentialModel` / `AccountSubscriptionModel` / `AccountModel.account_type` / 概览字段；`check_validity()` 的 `(valid, overview)`。
- **原因**：这是"结果一致"唯一可验证的保证；没有基线，"等价"只是口头承诺。
- **备选方案**：靠 code review 人工比对 12 个平台。不可靠。

### 2. `PlatformEnv` 放在 `app/platforms/platform_env.py`，范围刻意收窄
- **决策**：`PlatformEnv` 只提供账号操作实际用到的能力：`log(msg)`、`get_config(key, default)` / `get_config_all()` / `set_config(key, value)`、`proxy_pool`、`proxy`、`extra`、`get_captcha(provider_key=None)` / `solve_turnstile(page_url, site_key)`、`get_executor()`，全部懒加载并由 `ExitStack` 在退出时释放。`RegistrationEnv` 继承 `PlatformEnv`。
- **原因**：`WindsurfPlatform._handle_generate_link` 需要 Turnstile，`ChatGPTPlatform.check_valid` 需要 `proxy_pool`，多处 `_get_config` 需要配置读写；除此之外账号操作不需要邮箱、OTP、手机号。范围收窄到这些能力即可，不引入 `PlatformEnv` 的子类或配置对象。
- **契约**：`platforms/operations.py` 定义 `PlatformEnvProtocol`（`typing.Protocol`），平台层只依赖协议，不依赖 `app/platforms/` 实现，保持依赖方向 `app -> platforms` 单向。

### 3. `ActionSpec` 最小形态 + 平台级 `actions` 类属性
- **决策**：`platforms/operations.py` 定义：
  ```python
  @dataclass(slots=True)
  class ActionSpec:
      id: str
      label: str
      handler: Callable[[Any, Account, dict[str, Any], PlatformEnvProtocol], ActionResult]
      params: list[dict[str, Any]] = field(default_factory=list)
      sync: bool = False
      aliases: tuple[str, ...] = ()
  ```
  `BasePlatform` 提供 `actions: tuple[ActionSpec, ...] = ()`、`get_platform_actions()`（遍历 `actions` 输出与现状相同的 dict）、`execute_action(action_id, account, params, env)`（按 `id` 或 `aliases` 匹配后调用 handler，未命中抛 `NotImplementedError`，文案与现状一致）。各平台在类体里用普通函数或 `staticmethod` 定义 handler 并在 `actions` 中引用。
- **原因**：数据类 + 类属性已能表达"单一来源"，不需要装饰器、注册表或新的元类。列表输出仍是 dict，`PlatformRuntime.list_actions()` 的 `PlatformAction` 组装逻辑无需改动。
- **别名处理**：现状中每个平台 `execute_action()` 内部的 `if action_id in {...}` 集合，原样搬到对应 `ActionSpec.aliases`，不改名、不合并。`anything` 的 `generate_checkout_link` 别名含 `payment_link` / `get_cashier_url`，`cursor` 的 `get_account_state` 别名含 `get_user_info` / `query_state`。
- **备选方案**：统一标准 action ID。违反"结果一致"约束，且会破坏 `register.py` 的 follow-up 与前端调用，明确拒绝。

### 4. `ActionResult` 字段与现状落库规则一一对应
- **决策**：`ActionResult(ok, data, error, credentials, oauth_tokens, plan, overview)`。平台 handler 把原本放在 `data` 里、且落在 `PERSISTED_ACTION_DATA_KEYS` 集合内的键，按现状规则拆到对应字段：蛇形 OAuth 键（`access_token` / `refresh_token` / `id_token` / `client_id` / `client_secret` / `firebase_refresh_token`）放 `oauth_tokens`，其余放 `credentials`；`data` 的形状保持不变（仍包含这些键，前端和日志会读）。
- **`platform_runtime.py` 的新逻辑**：`credentials` 非空则合并进 `AccountCredentialModel`；`oauth_tokens` 非空则更新 `AccountOAuthCredentialModel` 的 `access_token` / `refresh_token` / extra；两者任一非空则 `account_type = "with_credentials"`；`plan` 非空或 `overview` 非空则按现状规则更新 `AccountSubscriptionModel`；任一写入发生才 `session.add(model)` 并提交。删除 `PERSISTED_ACTION_DATA_KEYS`。
- **原因**：键名猜测改为显式声明，但落库目标与合并语义不变。

### 5. 概览拼装：通用骨架留在编排层，平台专属分支迁回平台
- **决策**：`_build_account_overview(platform, data)` 拆为两部分。平台无关的骨架（`platform` / `checked_at` / `valid` / `actual_email` / `trial_eligible` / `trial_length_days` / `has_valid_payment_method` / 通用额度字段 / `usage_breakdowns` / `quota_note` / chips）保留在 `app/platforms/account_overview.py` 作为 `build_account_overview(platform, data)`；`cursor` 的 `usage_models` 与 `kiro` 的 `breakdowns` 两个分支分别迁入 `CursorPlatform` / `KiroPlatform`，由平台在返回 `ActionResult` 时调用骨架函数并追加自己的字段后放入 `overview`。
- **触发条件不变**：现状只有 `STATEFUL_ACTION_IDS` 中的动作会生成概览。新实现中，只有 `get_account_state` / `query_state` 对应的 `ActionSpec` handler 才会填 `overview`，其余动作 `overview` 为 `None`，编排层不做任何按动作 ID 的判断。
- **收银台链接**：`CASHIER_URL_ACTION_IDS` 与 `_extract_action_url()` 在运行时没有读取方（`register.py` 直接读 `data`），随 `PERSISTED_ACTION_DATA_KEYS` 一并删除。

### 6. `check_valid(account, env) -> CheckResult` 与生命周期钩子
- **决策**：`CheckResult(valid: bool, overview: dict)`。`PlatformRuntime.check_validity()` 返回 `(result.valid, result.overview)`。`refresh_lifecycle_tokens(account, env, *, for_cpa=False)`、`refresh_and_sync_cpa(account, tokens, env)`、`create_oauth_worker(env)`、`on_registered(account, log, *, config)`（保持 classmethod，签名不变）、`export_cpa(credentials)`（保持 classmethod，签名不变）。
- **原因**：`on_registered` / `export_cpa` 不依赖实例状态，无需改签名；其余方法改为显式传入 `env`，彻底去掉 `self.config`。
- **删除**：`get_last_check_overview()`、`get_trial_url()`、`get_quota()`（无平台在 `check_valid` 之外使用）。

### 7. `Windsurf` 注册后自动升级改为经 `PlatformRuntime` 执行
- **决策**：`_auto_followup_windsurf_payment()` 不再直接持有 `platform` 实例调用 `execute_action`，改为 `PlatformRuntime().execute_action("windsurf", account_id, action_id, params)`，随后把返回的 `data` 合并进 `account.extra` 的逻辑保持不变。
- **原因**：注册流程引入 `RegistrationRunner` 后任务层不再持有平台实例；走 `PlatformRuntime` 同时让这次动作的凭证落库与其他动作一致。`action_id` 与 `params` 的构造逻辑逐字保留。

## Risks / Trade-offs

- **[Risk] 基线快照依赖真实平台类的 import 副作用** → Mitigation：测试中 mock `core.http` / `PlaywrightExecutor` 等外部依赖，不发起网络请求；若某平台 import 即触发网络，则在基线测试中 `monkeypatch` 其 HTTP 客户端。
- **[Risk] `ActionResult.data` 与 `credentials` 同时携带同一键，前端读取路径改变** → Mitigation：`data` 形状保持不变，只是额外拆一份到 `credentials` / `oauth_tokens`；基线测试断言 API 响应 `data` 与现状一致。
- **[Risk] `_build_account_overview` 的 `cursor` / `kiro` 分支迁移时漏掉字段** → Mitigation：基线测试对这两个平台的概览做完整 dict 快照比对。
- **[Risk] `platform_runtime.execute_action` 当前在 `NotImplementedError` 时返回 `{"error_type": "not_supported"}`** → Mitigation：保留此分支与文案。

## Migration Plan

1. 在未改动的代码上编写并提交基线快照测试，确认全部通过。
2. 新增 `platforms/operations.py` 与 `app/platforms/platform_env.py`，`RegistrationEnv` 改为继承 `PlatformEnv`。
3. 迁移 `BasePlatform`：`actions` 类属性、`get_platform_actions()`、`execute_action(env)`、`CheckResult` 签名、生命周期钩子签名；删除 `capabilities` / `_handle_*` / `get_last_check_overview` / `get_trial_url` / `get_quota`。
4. 逐平台迁移 `check_valid`、`actions`、`execute_action` 与生命周期钩子，每迁一个平台跑一次对应基线测试。
5. 迁移 `PlatformRuntime` 与 `app/platforms/account_overview.py`，更新 `account_checks` / `lifecycle` / `task_handlers` 调用方与 `register.py` 的 Windsurf follow-up。
6. 删除 `platforms/capability_registry.py` 的 `CapabilityRegistry` 类（保留 `STANDARD_CAPABILITIES` 中被平台引用的标签与参数 schema 数据，若无引用则整文件删除）。
7. 运行完整 `pytest`、`npm run lint`、`npm run build`。
