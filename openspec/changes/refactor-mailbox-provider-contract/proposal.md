# Proposal

## Why

当前 Mailbox 接口主要服务 Platform 注册流程，缺少供 Workbench 按需浏览邮件列表与单封正文的能力；同时，上游访问句柄（ID / Token / Email）、驱动内部 HTTP Session 初始化以及注册资源与服务会话的持久化恢复之间存在断裂与不一致，导致缓存失效、重启或外部直连时无法可靠读取同一邮箱。需要在实施前先统一公共契约、持久化映射与 Workbench 浏览交互，避免继续扩散字段与认证差异。

## What Changes

- **BREAKING** 将 `BaseMailbox.get_email()` 更名为 `acquire_mailbox()`，并将 `MailboxAccount.account_id` 更名为 `external_id`，直接更新全部驱动、工厂、Platform 协议、身份解析、服务层及测试，不保留旧名别名或包装器。
- 为邮箱 Provider 新增结构化单次读取契约（`list_messages()`、`get_message()`、摘要/详情/分页模型与找不到邮件错误）；保留 `get_current_ids()`、`wait_for_code()`、`wait_for_link()` 及 `on_registration_event()` 的参数与注册语义，并使其复用新的邮件访问能力。
- 统一上游访问句柄语义并复用现有数据库字段（不新增列、不迁移历史数据）：唯一 Token 存入 `external_id`；同时存在独立 ID 与 Token 时，ID 存入 `external_id`，独立认证上下文存入现有额外 JSON；仅按 Email 读取的供应商继续使用邮箱地址。统一映射 `provider_sessions`（`external_id` / `resource_value` / `context_json`）与 `account_provider_resources`（`resource_id` / `resource_value` / `credentials_json`）。
- 修复注册资源保存丢凭据/写简称 `provider_key` 的问题，打通“获取邮箱 → 持久化 → 清缓存/释放客户端 → 重建读取”全链路；修复 Freemail、MoeMail 在直连及恢复后未初始化 HTTP Session 即读取的 Bug，禁止读取失败时自动创建新账号或新邮箱替代。
- **BREAKING** 将 Workbench 邮箱交互与管理端 API 从验证码等待模式切换为按点击浏览模式（“获取邮箱 / 绑定直连 → 获取邮件列表 → 点击查看详情”）：移除 `/api/provider-workbench/mailbox/wait-code` 与 `wait-link`，新增直连会话绑定、单次邮件列表及单封详情端点；保留 Platform 与 `/v1` 公开等待 API 不变（本轮 `/v1` 不新增列表/详情端点）。
- 整合远程 `main@c6a4e71` 的 `direct_fields` 动态字段声明、移除手写 `extra` 输入以及 Instant Mail 按资源选择后端的改动；本轮调整范围内声明的 `direct_fields` 全部必填（前后端一致校验），Workbench 不提供 Session Token 或手写 JSON 输入，需要会话登录的外部 ID 直连由后端使用设置凭据登录并将 Session Token 持久化到服务会话。
- **暂缓边界**：暂缓 Instant Mail 按四种后端动态调整直连输入框、标签和必填校验，保留其原有输入与校验行为（通用全部必填改动不覆盖 Instant Mail）；Instant Mail 仍完成公共契约适配与现有资源路由行为保留。

## Capabilities

### New Capabilities

- `mailbox-message-access`: 定义统一的邮箱获取、结构化邮件列表与单封详情访问契约、上游句柄与现有持久化字段映射，以及直连/恢复时的认证初始化与错误区分。
- `mailbox-workbench-browsing`: 定义 Workbench 邮箱区按用户点击获取邮箱、绑定直连会话、拉取邮件摘要列表、按需查看正文及动态直连字段校验的交互边界。

### Modified Capabilities

- `mailbox-provider-refinement`: 更新默认轮询等待需求以复用统一邮件列表/详情契约，明确注册方法保留语义以及 `FallbackMailbox` 对新增操作的一致委托。
- `provider-api-console`: 更新 `/workbench` 管理端邮箱端点与交互场景，将邮箱操作从等待验证码/链接切换为直连会话绑定、邮件列表浏览与单封详情读取，保留 SMS 管理端功能。

## Impact

- 驱动与公共契约：`providers/mailbox/base.py`、13 个具体邮箱驱动与 `FallbackMailbox`。
- 注册调用链与持久化：`platforms/base.py`、`core/identity.py`、`app/providers/provider_factory.py`、`db/database.py`（复用现有列）及 `app/providers/provider_service.py`。
- 管理端与公开 API / OpenAPI：`api/provider_workbench.py`、管理端与 `/v1` OpenAPI 规范（`api/provider_v1.py` 仅同步内部调用，不新增 `/v1` 端点）。
- 前端 Workbench：`frontend/src/pages/ProviderWorkbench.tsx`、`frontend/src/lib/provider-api.ts` 及前端单测。
- 跨层验证：完整 `pytest`、前端 `npm run test` / `lint` / `build`、OpenAPI 漂移检查与 OpenSpec 严格校验。
