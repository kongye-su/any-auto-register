# Tasks

## 1. 建立注册行为基线（在任何代码改动之前）

- [x] 1.1 新增 `tests/test_registration_behavior_baseline.py`，以 mock 邮箱 / 验证码 / 手机号 / 浏览器依赖的方式，对 12 个平台的每条注册路径（`protocol` / `headless` / `headed` / `oauth_browser`）快照：实际调用的 worker 类与构造参数、OTP / 链接回调的 keyword / timeout / code_pattern、是否申请手机号回调、返回的 `Account` 完整字段（含 `extra` 的 `identity` / `verification_mailbox` / `provider_resources`）；运行 `pytest tests/test_registration_behavior_baseline.py -v` 通过并提交为基线。

## 2. 注册契约与编排层建设（`platforms/` 契约 + `app/platforms/` 编排）

- [x] 2.1 建立极简注册契约模块 `platforms/registration.py`（包含 `RegistrationResult`、`RegistrationEnvProtocol`、`RegistrationError` 及其子类），并将 `platforms/base.py` 精简为声明式元数据（`oauth_executors`、`oauth_headless_requires_reuse`）、`default_password()` 与 3 个可选直调方法（`register_protocol`、`register_browser`、`register_oauth`），移除 `BasePlatform.register()`、`build_*_adapter()`、身份解析、元数据挂载与 `mailbox` 强耦合；验证导入 `platforms.base` 与 `platforms.registration` 无循环依赖。
- [x] 2.2 实现 `app/platforms/registration_env.py`（`RegistrationEnv`），使用 `ExitStack` 管理懒加载资源（`otp_callback`/`wait_otp`、`link_callback`/`wait_link`、按需申请且退出必释放的 `phone_callback`、按需创建且退出必关闭的 `get_executor`、`get_captcha`/`solve_turnstile` 候选回退、`timeout` 与 `get_config`/`get_config_all`），并编写/更新 `tests/test_registration_phone_callbacks.py` 验证未请求时不分配手机号、异常时仍触发清理、executor 自动关闭以及 Turnstile 顺序回退，运行 `pytest tests/test_registration_phone_callbacks.py -v` 通过。
- [x] 2.3 实现 `app/platforms/registration_runner.py`（`RegistrationRunner`），完成执行器解析、身份解析、扁平 3 路路由（先判 `oauth_browser`，再判 `headless`/`headed` 与 `protocol`）、OAuth 执行器与无头浏览器复用校验、以及 `RegistrationResult -> Account` 转换与 `identity` / `verification_mailbox` / `provider_resources` 挂载；新增 `tests/test_registration_runner.py` 覆盖所有路由、拒绝场景与元数据收敛，运行 `pytest tests/test_registration_runner.py -v` 通过。
- [x] 2.4 将 `tests/test_registration_behavior_baseline.py` 的驱动方式从 `BasePlatform.register()` 切换为 `RegistrationRunner().run()`，断言内容不变；运行该文件通过，证明编排切换后 12 个平台的 worker 参数、OTP / 链接回调参数、手机号申请时机与 `Account` 完整字段与基线一致。

## 3. 迁移协议单路径与简单多路径平台插件

- [x] 3.1 迁移 `anything`、`blink`、`cerebras` 三个协议邮箱平台插件（[platforms/anything/plugin.py](file:///C:/Users/17526/Desktop/code/any-auto-register/platforms/anything/plugin.py)、[platforms/blink/plugin.py](file:///C:/Users/17526/Desktop/code/any-auto-register/platforms/blink/plugin.py)、[platforms/cerebras/plugin.py](file:///C:/Users/17526/Desktop/code/any-auto-register/platforms/cerebras/plugin.py)）至 `register_protocol(env)`，内联删除薄壳 `blink/protocol_mailbox.py` 与 `cerebras/protocol_mailbox.py`（保留含魔法链接解析的 `anything/protocol_mailbox.py`）；通过针对性单元测试验证三者可经 `RegistrationRunner` 正常路由与映射结果。
- [x] 3.2 迁移 `cursor`、`openblocklabs`、`tavily`、`trae`、`windsurf` 五个多路径平台插件至 `register_protocol(env)` / `register_browser(env)` / `register_oauth(env)`，设置 `oauth_executors` 与 `oauth_headless_requires_reuse`，内联删除薄壳 `*/protocol_mailbox.py` 并保留 `WindsurfPlatform` 生成链接动作的 Turnstile 能力；通过单元测试验证 `tavily` 拒绝非 `headed` OAuth、`cursor`/`trae`/`windsurf` 的协议与浏览器路径以及 `windsurf` 动作正常。
- [x] 3.3 迁移 `kiro` 平台插件（[platforms/kiro/plugin.py](file:///C:/Users/17526/Desktop/code/any-auto-register/platforms/kiro/plugin.py)）至 `register_protocol` / `register_browser` / `register_oauth`，视 `platforms/kiro/protocol_mailbox.py` 体量决定内联或直调；通过单元测试验证 3 条路径映射与 `oauth_headless_requires_reuse` 校验通过。

## 4. 迁移高复杂度平台插件（`chatgpt`、`grok`、`github`）

- [x] 4.1 迁移 [platforms/chatgpt/plugin.py](file:///C:/Users/17526/Desktop/code/any-auto-register/platforms/chatgpt/plugin.py) 至 `register_protocol` / `register_browser` / `register_oauth` 与 `default_password()`，移除 `Adapter` 装配并通过 `env.mailbox` / `env.identity` 构造 `_MailboxEmailService`；同步更新 [tests/test_chatgpt_oauth_requirements.py](file:///C:/Users/17526/Desktop/code/any-auto-register/tests/test_chatgpt_oauth_requirements.py) 并运行 `pytest tests/test_chatgpt_oauth_requirements.py -v` 通过。
- [x] 4.2 迁移 [platforms/grok/plugin.py](file:///C:/Users/17526/Desktop/code/any-auto-register/platforms/grok/plugin.py) 至 `register_protocol` / `register_browser` / `register_oauth`，保留 `GrokProtocolMailboxWorker` 与 `GrokProtocolOauthWorker`；同步更新 [tests/test_grok_protocol_register.py](file:///C:/Users/17526/Desktop/code/any-auto-register/tests/test_grok_protocol_register.py) 并运行 `pytest tests/test_grok_protocol_register.py -v` 通过。
- [x] 4.3 迁移 [platforms/github/plugin.py](file:///C:/Users/17526/Desktop/code/any-auto-register/platforms/github/plugin.py) 至 `register_browser(env)` 与 `default_password()`，将原 `_browser_preflight` 风险提示直接写入 `register_browser(env)` 入口；同步更新 [tests/test_github_registration.py](file:///C:/Users/17526/Desktop/code/any-auto-register/tests/test_github_registration.py) 并运行 `pytest tests/test_github_registration.py -v` 通过。

## 5. 切换应用层入口并删除旧注册编排代码

- [x] 5.1 更新 [app/tasks/task_handlers/register.py](file:///C:/Users/17526/Desktop/code/any-auto-register/app/tasks/task_handlers/register.py) 与 [app/platforms/platform_runtime.py](file:///C:/Users/17526/Desktop/code/any-auto-register/app/platforms/platform_runtime.py)，将 `_do_one` 切换为调用 `RegistrationRunner().run(...)`，移除 `PlatformRuntime.create_registration_platform` 及 `RegisterConfig` 中废弃的注册回调字段（如 `phone_callbacks`）；运行任务注册相关测试验证单次/并发注册流程、落库与 Windsurf/Grok follow-up 均正常。
- [x] 5.2 删除旧的 `platforms/registration/` 目录（`adapters.py`、`flows.py`、`helpers.py`、`models.py`、`errors.py`、`__init__.py`），确认全仓无 `build_browser_registration_adapter` / `build_protocol_mailbox_adapter` / `build_protocol_oauth_adapter` / `BrowserRegistrationFlow` / `ProtocolMailboxFlow` / `ProtocolOAuthFlow` 残留引用。

## 6. 集成验证与架构文档收敛

- [x] 6.1 运行完整后端测试套件 `pytest`，确认全部用例通过且无导入错误或警告回归。
- [x] 6.2 将 [docs/platforms-architecture.mmd](file:///C:/Users/17526/Desktop/code/any-auto-register/docs/platforms-architecture.mmd) 同步更新为重构后的真实结构（与 [docs/platforms-architecture-target.mmd](file:///C:/Users/17526/Desktop/code/any-auto-register/docs/platforms-architecture-target.mmd) 保持一致），并确认 `platforms/__init__.py` 扫描加载全部 12 个平台无异常。
