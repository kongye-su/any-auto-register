# Design

## Context

参见 `proposal.md` 的背景与目标以及 `docs/platforms-architecture-target.mmd` 目标架构图。

当前注册执行路径存在三处结构性约束：
1. 编排逻辑（身份解析、路由、Flow、Adapter、Artifacts、结果转 `Account`）全部下沉在 `platforms/base.py` 与 `platforms/registration/` 内，但 `platforms/` 不能直接导入 `app/providers` 与 `db/config_store`，导致 `app/platforms/platform_runtime.py` 不得不通过 `RegisterConfig` 注入 9 个工厂/配置回调函数。
2. `app/platforms/` 已经存在（包含 `platform_runtime.py`、`platforms.py`、`actions.py`），负责平台发现、运行时装配与账号动作执行，是承载注册编排的自然归属。
3. 本仓库处于发布前清理重构期，**明确不要求向后兼容**（见 `AGENTS.md`），因此不保留旧的 `Adapter`、`Flow`、`BasePlatform.register()` 或兼容别名。

## Goals / Non-Goals

**Goals:**
- 将单次注册编排整体上移至 `app/platforms/`，新增 `registration_runner.py`（`RegistrationRunner`）与 `registration_env.py`（`RegistrationEnv`），统一完成身份解析、前置校验、懒加载资源托管、3 路路由和结果收敛。
- 彻底删除 `platforms/registration/adapters.py`、`flows.py`、`helpers.py`、`models.py` 中的编排与适配器代码；平台插件通过直调方法 `register_protocol(env)` / `register_browser(env)` / `register_oauth(env)` 实现注册。
- 精简 `platforms/base.py` 与 `RegisterConfig`，移除注册专用回调注入和 `BasePlatform` 对 `mailbox` 的强持有。
- 内联仅 ~40 行且无独立算法的薄壳 `*/protocol_mailbox.py`，减少无意义跳转层。

**Non-Goals:**
- 不改造并发调度、HeroSMS 号码复用循环、落库、follow-up 逻辑（仍由 `app/tasks/task_handlers/register.py` 负责）。
- 不改造账号后置操作（`check_valid`、`get_quota`、`capabilities`、`execute_action`、`refresh_lifecycle_tokens`、`export_cpa` 等），也不拆分账号操作接口。
- 不修改 HTTP API 契约、前端页面或数据库表结构；前端密码输入、别名清理与禁止自定义邮箱由独立变更 `refactor-platform` 处理。

## Decisions

### 0. 先锁定基线，再动代码
- **决策**：实施第一步是在当前代码上新增 `tests/test_registration_behavior_baseline.py`，以 mock 的邮箱、验证码、手机号与浏览器依赖，逐平台快照并固化为断言：`BasePlatform.register()` 实际调用的 worker 类与构造参数、OTP / 链接回调的 keyword / timeout / code_pattern、手机号回调是否被申请、最终返回的 `Account` 完整字段（含 `extra`）。重构完成后同一份测试改为经 `RegistrationRunner().run()` 驱动，断言内容不变。
- **原因**：去掉 `Adapter` / `Flow` 后，这些参数从声明式字段沉到了方法体内，只能靠执行路径验证等价；基线测试是"结果一致"唯一可验证的保证。
- **备选方案**：靠 code review 人工比对 12 个平台。不可靠。

### 1. 编排层落点：`app/platforms/registration_runner.py` + `app/platforms/registration_env.py`
- **决策**：将注册编排放在现有 `app/platforms/` 包中（与 `platform_runtime.py`、`platforms.py`、`actions.py` 平级），不新建重复的 `app/platform/` 目录，也不新开 `app/registration/` 顶层包。
- **原因**：`app/platforms/` 已经是应用层与 `platforms/` 插件层的唯一边界；将注册编排与 `PlatformRuntime` 放在一起，可直接复用 `provider_factory`、`config_store`、`core.identity` 与 `platforms.get()`，完全消除 `RegisterConfig` 上 9 个面向注册的反向注入回调。
- **备选方案**：在 `app/registration/` 新建独立包。虽然边界也清晰，但与 `app/platforms/platform_runtime.py` 存在重复装配，且用户明确要求将编排放在 `app/platform(s)` 中。

### 2. 用 `RegistrationEnv`（`ExitStack` 懒加载门面）替代 `Adapter + Flow + Artifacts`
- **决策**：由 `RegistrationRunner` 在 `with RegistrationEnv(...) as env:` 作用域内执行平台注册方法。平台按需调用：
  - `env.email`、`env.password`、`env.proxy`、`env.headless`、`env.executor_type`、`env.extra`、`env.identity`、`env.log(msg)`
  - `env.oauth_provider`、`env.chrome_user_data_dir`、`env.chrome_cdp_url`
  - `env.timeout(*keys, default=...)`
  - `env.otp_callback(keyword="", timeout=None, code_pattern=None, wait_message=..., success_label=...)` / `env.wait_otp(...)`
  - `env.link_callback(keyword="", timeout=None, wait_message=..., success_label=..., preview_chars=80)` / `env.wait_link(...)`
  - `env.phone_callback()`（首次调用时才调用 `provider_factory.build_phone_callbacks(env)` 并将 `cleanup` 注册进 `ExitStack`）
  - `env.get_captcha(provider_key=None)` / `env.solve_turnstile(page_url, site_key)`
  - `env.get_executor()`（首次调用时创建 `ProtocolExecutor` 或 `PlaywrightExecutor` 并通过 `ExitStack.enter_context()` 自动关闭）
  - `env.get_config(key, default="")` / `env.get_config_all()`
  - `env.mailbox`（保留给 `chatgpt` 的 `RegistrationEngine` 所需的底层 mailbox 适配）
- **原因**：
  - 消除所有 `OtpSpec`、`LinkSpec`、`use_captcha`、`use_executor`、`use_captcha_for_mailbox` 声明式开关与预构建 `Artifacts`。
  - 避免不需要短信验证码的平台在浏览器模式下误初始化 SMS 回调。
  - 异常退出时 `ExitStack` 保证所有已申请资源（phone、executor）按后进先出顺序确定性释放。
- **备选方案**：保留轻量 Flow 类但取消 Adapter。仍无法消除回调倒置和重复的 OAuth 路由，收益不如直接单向调用。

### 3. 扁平 3 路路由：先判 `identity_provider`，再判 `executor_type`
- **决策**：`RegistrationRunner.run()` 按以下顺序校验并路由：
  1. 解析 `executor_type`（支持 `"default"` 按 `protocol -> headless -> headed` 选择首个受支持执行器，并校验在 `platform.supported_executors` 中）。
  2. 规范化 `identity_provider` 并校验在 `platform.supported_identity_modes` 中，随后通过 `core.identity.create_identity_provider(...)` 解析 `IdentityMaterial`。
  3. 路由分派：
     - 若 `identity.identity_provider == "oauth_browser"`：校验 `executor_type in platform.oauth_executors`（若非空）；若 `executor_type == "headless"` 且 `platform.oauth_headless_requires_reuse` 为真，校验存在 `chrome_user_data_dir` 或 `chrome_cdp_url`；调用 `platform.register_oauth(env)`。
     - 否则（`mailbox` 模式）：校验 `identity.email` 与 `identity.has_mailbox`；若 `executor_type in ("headless", "headed")` 调用 `platform.register_browser(env)`，否则调用 `platform.register_protocol(env)`。
- **原因**：把原先分散在 `BrowserRegistrationFlow` 与 `ProtocolOAuthFlow` 的两套 OAuth 逻辑合并为单一入口 `register_oauth(env)`；`tavily` 等仅允许 `headed` OAuth 的平台只需声明 `oauth_executors = ("headed",)`，彻底消除 lambda 抛错 hack。
- **契约细节**：`BasePlatform` 默认实现三个方法均抛出 `RegistrationUnsupportedError`，子类只覆盖自己支持的方法；声明 `oauth_executors: tuple[str, ...] = ()`、`oauth_headless_requires_reuse: bool = False`、`default_password(self) -> str`。

### 4. `platforms/` 保留极简契约，彻底移除 `platforms/registration/` 编排实现
- **决策**：删除 `platforms/registration/adapters.py`、`flows.py`、`helpers.py`、`models.py`。将精简后的共享契约（`RegistrationResult`、`RegistrationEnvProtocol`、`RegistrationError` 及 5 个异常子类）统一放在 `platforms/registration.py`（或 `platforms/base.py` 与 `platforms/errors.py`）；推荐保留单文件 `platforms/registration.py` 承载 `RegistrationResult`、`RegistrationEnvProtocol` 与 `RegistrationError` 子类，保持模块职责单一且导入路径短小清晰。
- **RegisterConfig 精简**：账号检查与动作执行（如 `WindsurfPlatform._handle_generate_link` 需调用 Turnstile、`ChatGPTPlatform.check_valid` 需 `proxy_pool`、`_get_config` 需读配置）仍会实例化平台类，因此 `RegisterConfig`（或重命名为 `PlatformConfig`）仅保留账号操作真正用到的字段（`executor_type`、`proxy`、`extra`、`proxy_pool`、`config_getter`、`config_setter`、`config_all` 以及供动作层调用的 `captcha_factory` / `captcha_configured` / `captcha_keys`），移除 `phone_callbacks` 等纯注册字段与 `BasePlatform.mailbox`。
  - 注：验证码候选解析与 `solve_turnstile_with_fallback` 可抽成 `app/platforms/captcha.py` 或共享辅助函数，同时服务 `RegistrationEnv` 与 `Windsurf` 的 `generate_link` 动作，避免逻辑重复。

### 5. 薄壳 `*/protocol_mailbox.py` 清理策略
- **决策**：
  - **直接内联并删除文件**（仅 30~50 行薄壳）：`blink`、`cerebras`、`cursor`、`openblocklabs`、`tavily`、`trae`、`windsurf` 的 `protocol_mailbox.py` 逻辑直接移入对应 `plugin.py` 的 `register_protocol(env)`（或留在 `core.py` 的纯函数），减少一层无状态包装类。
  - **保留独立模块**：
    - `platforms/anything/protocol_mailbox.py`（含 magic link 追踪跳转与解析逻辑，约 133 行）
    - `platforms/chatgpt/register.py` + `protocol_mailbox.py`（含 `_MailboxEmailService` 适配 `RegistrationEngine`）
    - `platforms/grok/protocol_register.py` + `protocol_mailbox.py`（含 `GrokProtocolOauthWorker` 与 `protocol_signup/`，且被 `test_grok_protocol_register.py` 与 `app/accounts/grok_oauth.py` 使用）
    - `platforms/kiro/protocol_mailbox.py`（先检查体量，若薄则内联，若含独立协议流程则保留）

## Risks / Trade-offs

- **[Risk] `WindsurfPlatform._handle_generate_link` 仍需 `solve_turnstile_with_fallback`（非注册路径）** → Mitigation：将 Turnstile 回退逻辑抽成无状态辅助函数（或保留极薄委托给 `captcha_solver` 注入），避免注册重构破坏 Windsurf 账号动作。
- **[Risk] `ChatGPTPlatform` 注册引擎依赖 `email_service` 对象（含 `mailbox` + `mailbox_account`）** → Mitigation：`RegistrationEnv` 暴露 `env.mailbox` 与 `env.identity`，`ChatGPTPlatform.register_protocol(env)` 直接用这两者构造 `_MailboxEmailService`，无需在 `BasePlatform` 上保留 `self.mailbox`。
- **[Risk] `provider_factory.build_phone_callbacks(ctx)` 当前读取 `ctx.platform_name`、`ctx.proxy`、`ctx.extra`、`ctx.log`** → Mitigation：`RegistrationEnv` 保持同名属性/方法（`platform_name`、`proxy`、`extra`、`log`），无缝复用 `build_phone_callbacks` 并可直接简化其类型注解。
- **[Risk] 现有测试直接导入 `BrowserRegistrationAdapter` / `BrowserRegistrationFlow` / `build_*_adapter`** → Mitigation：全面更新 `tests/test_chatgpt_oauth_requirements.py`、`tests/test_github_registration.py`、`tests/test_grok_protocol_register.py`、`tests/test_registration_phone_callbacks.py`，并新增 `tests/test_registration_runner.py` 覆盖 3 路路由、OAuth 校验、懒加载清理与 `Account` 元数据收敛。

## Migration Plan

1. 先建立新契约（`platforms/registration.py`）与编排层（`app/platforms/registration_env.py`、`app/platforms/registration_runner.py`）。
2. 精简 `platforms/base.py`，将 12 个 `platforms/*/plugin.py` 一次性迁移为 `register_protocol` / `register_browser` / `register_oauth` 并清理薄壳 `protocol_mailbox.py`。
3. 切换 `app/tasks/task_handlers/register.py` 和 `app/platforms/platform_runtime.py` 使用 `RegistrationRunner`。
4. 删除旧的 `platforms/registration/` 目录下的 `adapters.py`、`flows.py`、`helpers.py`、`models.py`。
5. 更新并新增 pytest 用例，执行全量 `pytest` 验证无残留导入和回归。
