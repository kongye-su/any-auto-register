# Tasks

## 1. 基线核对与分叉代码整合

- [x] 1.1 将重构分支快进到本地 `main@592d51a` 并核对远程 `origin/main@c6a4e71` 分叉差异（本地独有 10 提交、远程独有 14 提交），确认不覆盖本地 REST/OpenAPI 实现。
- [x] 1.2 定位远程 `direct_fields` 动态字段、移除直连 `extra` 及 Instant Mail 按资源路由提交（`9a52024`、`ddbfb1b`、`1f8cb2c`），并确认 Freemail、MoeMail 读取前未初始化 `_session` 的源码缺陷。
- [x] 1.3 将远程提交 `9a52024`（Instant Mail 按元数据/域名路由）、`ddbfb1b`（`list_workbench_providers` / `_MAILBOX_DIRECT_FIELDS` / 移除直连 `extra`）与 `1f8cb2c`（前端动态直连字段）整合到当前 `refactor/provider-base` 分支，保留本地 RESTful 路由与 Pydantic/OpenAPI 类型定义；运行 `pytest tests/test_instant_mail_mailbox.py tests/test_provider_workbench_api.py` 与 `cd frontend && npm run test` 验证整合无回归。

## 2. Mailbox 公共契约与等待能力

- [x] 2.1 在 `providers/mailbox/base.py` 将 `MailboxAccount.account_id` 更名为 `external_id`、`BaseMailbox.get_email()` 更名为 `acquire_mailbox()`（移除旧名），并新增 `MailboxMessageSummary`、`MailboxMessageDetail`、`MailboxMessagePage`、`MailboxMessageNotFoundError` 以及抽象方法 `list_messages(account, *, limit=20, cursor=None)`、`get_message(account, message_id)`；编写契约单元测试覆盖纯 Token、ID+Token、纯 Email 三种资源表达、列表不拉正文及找不到邮件抛错，运行 `pytest` 对应测试通过。
- [x] 2.2 改造 `BaseMailbox.wait_for_code()` 与 `wait_for_link()` 使其复用 `list_messages()` 和 `get_message()`（优先读取 `detail.metadata.get("verification_code")` 再做正则提取），移除旧私有 `_fetch_messages()` 约定，保留 `get_current_ids()`、`on_registration_event()` 与所有原有参数/超时语义；编写单元测试验证 `before_ids` 去重、关键词仅出现在正文时能提取验证码/链接、超时抛出 `TimeoutError` 且普通 `list_messages()` 不触发轮询。

## 3. 13 个邮箱驱动、FallbackMailbox 适配与认证 Bug 修复

- [x] 3.1 适配 Token-only 驱动（`tempmail_lol.py`、`tempmail_web.py`、`duckmail.py`）：将唯一访问 Token 存入 `external_id`，移除 `extra` 中重复的 `token` 包装，实现 `acquire_mailbox()`、`list_messages()`、`get_message()`；用模拟响应测试验证列表不逐封请求详情、详情返回纯文本/HTML 正文且认证头/参数正确。
- [x] 3.2 适配 Email/账号 ID 驱动（`aitre.py`、`cfworker.py`、`freemail.py`、`outlook_email.py`）：按实际取信协议实现 `acquire_mailbox()`、`list_messages()`、`get_message()`，保留 Outlook 别名过滤与 `on_registration_event()` 标签行为；运行驱动单元测试验证不强求无用途 Token、正文可读且 Outlook 注册事件回归通过。
- [x] 3.3 适配 `instant_mail.py` 与 `testmail.py`：Instant Mail 适配新方法名、`external_id` 与列表/详情模型，保留四种后端（`temp-mail` / `temp-mail-io` / `HD` / `HD_GMAIL`）原请求协议及按资源路由行为（不调整其直连输入框/标签/必填规则）；Testmail 适配 `tag` 与 `created_at_ms` 元数据；扩展参数化测试覆盖列表、详情与正文关键词等待并运行通过。
- [x] 3.4 适配 `laoudo.py`、`moemail.py`、`ddg_email.py`、`generic_http.py`：保证 Laoudo 与 MoeMail 的邮箱/账号 ID 使用 `external_id` 且独立认证互不覆盖（Laoudo 读静态配置 `laoudo_auth`，MoeMail 使用 `extra["auth"]` 或配置认证），保留 DDG 转发/IMAP 及 Generic HTTP 管道变量上下文；运行模拟上游测试验证 ID 与认证隔离、正文读取及非空收件箱报错不被吞掉。
- [x] 3.5 更新 `FallbackMailbox`（`providers/mailbox/base.py`）：适配 `acquire_mailbox()` 并补齐 `list_messages()`、`get_message()` 委托，记录真实注册 `provider_key` 到 `extra["mailbox_provider_key"]`；通过单元测试验证同一邮箱所有读写操作固定落到原供应商，读取失败时不会切换并分配新邮箱。
- [x] 3.6 修复 `FreemailMailbox` 读取前 `_session` 未初始化 Bug（`providers/mailbox/freemail.py`）：抽取 `_ensure_session()`，在 `list_messages()`、`get_message()`、`get_current_ids()` 前按已配置 `admin_token` 或 `username/password` 初始化并复用 Session，缺失配置或登录失败直接报错且绝不调用 `/api/generate`；编写驱动及冷恢复测试验证直连、已有会话与账号资源恢复均带正确认证读取原邮箱。
- [x] 3.7 修复 `MoeMailMailbox` 读取前 `_session` 未初始化及误建新账号 Bug（`providers/mailbox/moemail.py`）：抽取 `_ensure_read_session(account)`，按 `extra["auth"]["session_token"]` → 配置 `session_token` / 账号密码登录的顺序重建 Session 并将所得 Token 写回 `account.extra["auth"]["session_token"]`；Token 过期仅允许同账号重登，认证缺失或登录失败直接报错，严禁调用 `_register_and_login()`；编写直连、自动账号冷恢复与无认证失败测试并运行通过。

## 4. Platform 调用链与持久化恢复打通

- [ ] 4.1 更新全仓库旧调用方：`platforms/base.py`、`core/identity.py`、`app/providers/provider_factory.py`、`app/providers/provider_service.py`、`app/providers/provider_settings.py`、`api/provider_v1.py` 及测试替身，全面改用 `acquire_mailbox()` 与 `external_id` 并清除残留的 `get_email` / `account_id` 引用；运行 Platform 注册与 `/v1` 相关 `pytest` 用例验证原有注册流程与公开等待接口无回归。
- [ ] 4.2 修复注册账号关联邮箱持久化（`platforms/base.py`、相关仓储与 `app/providers/provider_service.py`）：统一生成标准上下文 JSON（含真实注册 `provider_key` 如 `moemail_api`、必要的 `auth` 与 `metadata`，不复制静态配置），将主句柄写入 `account_provider_resources.resource_id`、邮箱写入 `resource_value`、标准上下文写入 `credentials_json`，保持外键 `account_id` 不变；编写数据库往返测试验证纯 Token、MoeMail 自动账号（ID+Token）与纯 Email 三类资源落库无凭据丢失。
- [ ] 4.3 统一 `provider_sessions` 与 `account_provider_resources` 恢复逻辑并实现直连认证持久化（`app/providers/provider_service.py`）：收口两张表的 `MailboxAccount` 构造与上下文保存函数（移除三层猜测回退），使外部直连登录取得的 `session_token` 持久化写入 `provider_sessions.context_json` 且过期重登后同步更新入库；编写“清空 `_cache` + 释放原驱动实例”冷恢复测试，验证纯 Token、Freemail、MoeMail、Generic HTTP 均可继续读取同一邮箱且不触发上游重新分配。

## 5. Provider 服务层、Workbench API 与 OpenAPI

- [ ] 5.1 在 `app/providers/provider_service.py` 实现 `bind_mailbox_session()`、`list_mailbox_messages()`、`get_mailbox_message()`，复用同一三选一目标解析入口（`session_id` / `account_resource_id` / 直连字段）；外部直连绑定完成认证与 `context_json` 入库后返回可复用 `session_id`（不拉列表、不调 `acquire_mailbox()`）；编写服务层单元测试覆盖三类目标、目标互斥、配置缺失、登录失败、邮件不存在及空列表与错误区分。
- [ ] 5.2 更新 `api/provider_workbench.py`：移除 `/mailbox/wait-code` 与 `/mailbox/wait-link`，新增 `POST /mailbox/sessions`（`201`）、`POST /mailbox/messages`（`200`）、`POST /mailbox/messages/detail`（`200`）及完整 Pydantic 请求/响应模型；后端按 `_MAILBOX_DIRECT_FIELDS` 强制校验非 `instant_mail_api` 供应商全部声明字段必填，同时保留 `instant_mail_api` 现有校验行为；补充 API 测试覆盖缺字段绕过请求、Instant Mail 回归、错误状态码（`400`/`404`/`501`/`502`/`503`/`504`）与敏感字段脱敏。
- [ ] 5.3 重新导出并核对管理端与 `/v1` OpenAPI 规范及接口文档，确保 `external_id` 语义、新 Workbench 邮件路由与 Pydantic Schema 完全一致且无残留废弃路由；运行 OpenAPI 漂移检查测试验证通过。

## 6. Workbench 前端邮件浏览界面

- [ ] 6.1 更新 `frontend/src/lib/provider-api.ts` 与 `frontend/test/provider-api.test.ts`：新增 `MailboxMessageSummary`、`MailboxMessageDetail`、`MailboxMessageListResponse` 类型及 `mailbox/sessions`、`mailbox/messages`、`mailbox/messages/detail` 请求构造，移除前端旧的 `mailbox/wait-code` / `mailbox/wait-link` 与手写 `extra` 逻辑；对非 `instant_mail_api` 供应商实施全部声明 `direct_fields` 必填校验，保留 `instant_mail_api` 原有校验并运行 `cd frontend && npm run test` 验证通过。
- [ ] 6.2 重构 `frontend/src/pages/ProviderWorkbench.tsx` 邮箱区交互：改为“获取邮箱 / 选择已有会话 / 选择账号资源 / 外部直连绑定 → 点击获取或刷新邮件 → 点击单封邮件查看详情”，空闲不轮询、列表不预取正文，支持 `has_more` 显式加载更多及 `is_complete === false` 窗口提示；切换供应商或目标来源时清理旧状态并取消/忽略在途旧请求，保持 SMS 区域功能不变。
- [ ] 6.3 实现空收件箱、加载态、读取/认证失败提示及纯文本/HTML 安全渲染（沙箱隔离或严格清洗，禁止执行邮件内主动脚本），使用模拟邮件验证内容可读、HTML 主动脚本不执行以及 Instant Mail 原有直连与 SMS 流程无回归。

## 7. 完整集成验证

- [ ] 7.1 运行完整后端 `pytest`，确认邮箱驱动、Platform 注册、持久化冷恢复、Workbench API、`/v1` API 与 OpenAPI 漂移测试全部通过（新用例仅使用模拟上游与合成邮箱数据）。
- [ ] 7.2 在 `frontend/` 依次执行 `npm run test`、`npm run lint`、`npm run build`，并运行 `openspec validate refactor-mailbox-provider-contract --strict`，确认全部通过后进入评审与归档准备。

## Workflow follow-up

- Instant Mail 按四种后端重设计直连输入框、标签与必填校验明确暂缓，留待后续独立变更处理。
- 实施与验证全部通过后，再执行规格同步（sync）与变更归档（archive）。
