# Proposal

## Why

当前平台注册链路耦合过重且层级过深：`execute_register_task` 经由 `BasePlatform.register()` 构造 `Adapter`（内含大量 lambda 与 `__import__`），再交由 3 个 `Flow` 反向回调 `worker_builder` / `register_runner` / `result_mapper`，最终才调用各平台注册实现。同时，身份解析、验证码回退、资源清理与结果收敛全部塞在 `platforms/base.py` 与 `platforms/registration/` 中，迫使 `app/platforms/platform_runtime.py` 通过 `RegisterConfig` 注入 9 个 provider/config 回调函数，并且 OAuth 注册路径在 `BrowserRegistrationFlow` 与 `ProtocolOAuthFlow` 中重复维护。

将注册编排整体上移至 `app/platforms/` 并改为“统一编排器 + 按需懒加载资源环境 + 平台直调方法”，能够彻底移除 `Adapter`/`Flow`/`Artifacts` 间接层，使 `platforms/` 回归纯粹的平台注册流程与账号操作实现。

## Constraints (Behavioral Equivalence)

- **严格只精简编排层，不得改变任何平台的实际注册流程与最终结果**：
  - 12 个平台的底层注册步骤、第三方 HTTP 请求/浏览器自动化交互顺序、OTP/链接匹配规则与默认超时、验证码求解与回退策略、失败/异常语义，以及最终落库生成的 `Account`（状态、凭据字段、`extra["identity"]`、`extra["verification_mailbox"]`、`extra["provider_resources"]` 等）必须与重构前保持一致。
  - 仅移除中间编排胶水（`Adapter` / `Flow` / `Artifacts` / 薄壳转发层）并将编排职责收口至 `app/platforms/`；严禁在重构过程中顺手修改业务规则、增删注册步骤、变更参数默认值或改动注册产物结构。

## What Changes

- **编排层上移至 `app/platforms/`**：
  - 新增 `app/platforms/registration_runner.py`（`RegistrationRunner`），统一负责执行器解析、身份解析、能力与 OAuth 规则校验、扁平 3 路路由分派，以及 `RegistrationResult -> Account` 转换与身份元数据挂载。
  - 新增 `app/platforms/registration_env.py`（`RegistrationEnv`），基于 `contextlib.ExitStack` 提供按需懒加载的资源访问（OTP 回调、邮件链接回调、手机号回调与退出自动清理、验证码解析与 Turnstile 回退、执行器创建与退出自动关闭），直接对接 `app/providers`、`core.identity` 与 `db.config_store`。
- **BREAKING：移除 `platforms/registration/` 编排间接层**：
  - 删除 `platforms/registration/adapters.py`、`platforms/registration/flows.py`、`platforms/registration/helpers.py`、`platforms/registration/models.py` 中的 `Adapter` / `Flow` / `OtpSpec` / `LinkSpec` / `RegistrationCapability` / `RegistrationArtifacts` / `RegistrationContext`。
  - 仅保留极简注册契约模型（`RegistrationEnvProtocol`、`RegistrationResult`、`RegistrationError` 及子类）供平台层与编排层共享。
- **BREAKING：精简 `BasePlatform` 契约与 `RegisterConfig`**：
  - 移除 `BasePlatform.register()`、`build_browser_registration_adapter()`、`build_protocol_mailbox_adapter()`、`build_protocol_oauth_adapter()`、身份解析、验证码候选与回退、结果转 `Account` 与身份元数据挂载等编排代码。
  - 在 `BasePlatform` 上提供 3 个可选直调注册方法：`register_protocol(env)`、`register_browser(env)`、`register_oauth(env)`，以及精简后的 OAuth 能力声明（`oauth_executors`、`oauth_headless_requires_reuse`）与默认密码钩子（`default_password()`）。
  - 清理 `RegisterConfig` 中仅供旧注册编排使用的回调注入，并去掉平台构造函数对 `mailbox` 参数的强耦合。
- **BREAKING：迁移全部 12 个平台插件与调用方**：
  - 将 12 个 `platforms/*/plugin.py` 迁移为直接实现 `register_protocol` / `register_browser` / `register_oauth`，消除所有 `Adapter` 装配、重复 OAuth 入口与 `__import__` lambda 样板；顺手内联仅 ~40 行的薄壳 `*/protocol_mailbox.py`（保留 `chatgpt`/`grok`/`anything` 等逻辑较重的独立注册模块）。
  - 更新 `app/tasks/task_handlers/register.py` 与 `app/platforms/platform_runtime.py`，由 `RegistrationRunner` 执行单次注册任务。
  - 更新对应单元测试覆盖新编排层、懒加载资源清理、OAuth 校验与平台注册行为。
- **目标架构文档**：同步更新 `docs/platforms-architecture-target.mmd` 作为本变更的目标架构蓝图（不保留任何向后兼容包装层）。
- **行为不变约束**：本次只精简编排，不改变注册流程本身。各平台的路由选择、执行器解析顺序、身份解析、密码生成、OTP / 邮件链接等待参数、验证码候选顺序、手机号申请与释放时机、落库 `Account` 字段与 `extra` 元数据、任务日志与错误文案，全部与重构前一致，并由重构前建立的基线测试锁定（见 `specs/platform-registration-orchestration/spec.md`）。

## Capabilities

### New Capabilities
- `platform-registration-orchestration`: 定义位于 `app/platforms/` 的统一注册编排层（`RegistrationRunner` + `RegistrationEnv`）与 `platforms/` 平台直调注册契约（`register_protocol` / `register_browser` / `register_oauth`），规范 3 路扁平路由、OAuth 规则校验、按需懒加载资源生命周期管理与注册结果收敛。

### Modified Capabilities
<!-- 无现有 spec 的行为需求发生变化 -->

## Impact

- **新增模块**：`app/platforms/registration_runner.py`、`app/platforms/registration_env.py`
- **重构/删除模块**：
  - `platforms/base.py`、`platforms/registration/`（删除 `adapters.py`/`flows.py`/`helpers.py` 等编排实现，精简保留契约与异常）
  - 12 个平台插件 `platforms/{anything,blink,cerebras,chatgpt,cursor,github,grok,kiro,openblocklabs,tavily,trae,windsurf}/plugin.py` 及薄壳 `protocol_mailbox.py`
  - `app/tasks/task_handlers/register.py`、`app/platforms/platform_runtime.py`
- **测试更新**：`tests/test_chatgpt_oauth_requirements.py`、`tests/test_github_registration.py`、`tests/test_grok_protocol_register.py`、`tests/test_registration_phone_callbacks.py`，以及新增 `RegistrationRunner` / `RegistrationEnv` 单元测试
- **外部 API / 数据库 / 前端**：无 HTTP API 契约或数据库表结构变更；注册任务对外表现与落库 `Account` 结构保持一致
