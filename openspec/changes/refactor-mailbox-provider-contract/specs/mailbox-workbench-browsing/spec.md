# Mailbox Workbench Browsing Spec Delta

## Purpose

定义 Workbench 邮箱区域按用户显式点击获取邮箱、绑定外部直连会话、浏览邮件摘要列表和按需读取正文的交互边界，同时统一动态直连字段校验并明确 Instant Mail 的暂缓范围。

## ADDED Requirements

### Requirement: Mailbox acquisition is a distinct user action
Workbench 邮箱区域 SHALL 提供清晰的“获取邮箱”操作，成功后展示分配得到的邮箱并将后续浏览绑定到该持久化会话。获取邮箱 MUST NOT 启动验证码或验证链接轮询，也 MUST NOT 自动查询邮件列表。

#### Scenario: User acquires a mailbox
- **WHEN** 用户选择邮箱供应商并点击“获取邮箱”
- **THEN** 页面显示邮箱地址与会话信息，不自动发起邮件列表查询或等待轮询

### Requirement: Mailbox browsing is explicitly requested
Workbench SHALL 仅在用户点击“获取邮件”/“刷新邮件”或显式分页操作时执行一次列表查询并展示邮件摘要。页面空闲时 MUST NOT 定时轮询，列表展示 MUST NOT 自动为每封邮件预取正文。

#### Scenario: User loads an inbox
- **WHEN** 用户点击“获取邮件”或“刷新邮件”
- **THEN** 页面请求当前目标的邮件摘要列表并展示结果或空收件箱状态，不等待新邮件

#### Scenario: Page remains idle
- **WHEN** 用户未点击读取、刷新或分页操作
- **THEN** 页面不自动发起任何邮件列表或详情请求

### Requirement: Selected message details are loaded on demand
Workbench SHALL 在用户点击某封邮件后请求该邮件详情并安全展示上游提供的纯文本或 HTML 正文，MUST NOT 执行邮件 HTML 中的主动脚本，也 MUST NOT 用验证码提取结果替代完整正文。切换邮箱或目标来源时 SHALL 清理旧选择并忽略在途旧请求的响应。

#### Scenario: User selects a message
- **WHEN** 用户点击当前列表中的某封邮件
- **THEN** 页面仅请求并展示该封邮件的详情与正文，不批量读取其他邮件正文

#### Scenario: User switches mailbox while a detail request is pending
- **WHEN** 用户切换邮箱目标后，前一个邮箱的详情请求才返回
- **THEN** 页面忽略旧响应，不把旧邮箱的邮件详情展示为新邮箱的当前邮件

### Requirement: Existing mailbox target sources remain usable
Workbench 邮箱浏览 SHALL 继续支持服务会话、已保存的注册账号关联邮箱资源和供应商外部直连三种目标来源，并通过同一后端目标解析入口提供一致的上游访问上下文。

#### Scenario: Read a saved account mailbox
- **WHEN** 用户选择已保存的注册账号邮箱资源并点击“获取邮件”
- **THEN** 后端使用该资源关联的真实 `provider_key`、邮箱地址、`resource_id` 及 `credentials_json` 上下文读取邮件列表

#### Scenario: Direct access uses a token as external ID
- **WHEN** 用户选择仅依赖唯一 Token 的供应商并填写 `external_id`
- **THEN** 后端将该值作为上游访问 Token 使用，不要求重复填写另一个邮箱 ID

### Requirement: In-scope declared direct fields are required
Workbench 前后端 SHALL 复用供应商的 `direct_fields` 声明，在本轮调整范围内将所有声明字段作为必填项（声明两个字段时 Email 与 `external_id` 均必填）。Instant Mail 的直连输入框、标签及校验调整明确暂缓，SHALL 保留其现有行为不受通用全必填改动影响。Workbench MUST NOT 提供 Session Token 或手写 extra JSON 输入框。

#### Scenario: In-scope provider declares two fields
- **WHEN** 用户选择的非 Instant Mail 供应商声明 Email 和 `external_id` 两个字段，但仅填写其中一个
- **THEN** 前端阻止提交并提示缺失字段，绕过前端的同类请求同样被后端以 400 拒绝

#### Scenario: Provider declares only external ID
- **WHEN** 用户选择仅声明 `external_id` 的供应商并填写该字段，且 Provider 已配置匹配认证
- **THEN** 前后端不要求填写 Email、Session Token 或额外 JSON

#### Scenario: Instant Mail direct field behavior remains deferred
- **WHEN** Instant Mail 用户按原有方式提交 `temp-mail.io` 邮箱地址且未填写 `external_id`
- **THEN** 前后端保留原有输入与校验行为，不因通用全必填规则拒绝该请求

### Requirement: Direct mailbox sessions obtain authentication on the backend
通过外部直连接入已有邮箱时，Workbench SHALL 先绑定直连会话；对于需要会话认证的供应商，后端 SHALL 使用设置中的匹配凭据登录并将 Session Token 写入持久化服务会话 `context_json`，返回可复用的会话目标。绑定操作 MUST NOT 自动查询邮件列表，也 MUST NOT 创建替代上游账号或邮箱。

#### Scenario: Bind an external mailbox without entering a session token
- **WHEN** 用户填写直连定位字段并接入需要会话认证的已有邮箱，且 Provider 设置包含有效登录凭据
- **THEN** 后端完成登录并将 Session Token 写入服务会话后返回会话目标，页面不要求输入 Session Token，直到用户点击“获取邮件”才查询列表

#### Scenario: Configured authentication is missing or rejected
- **WHEN** 外部直连目标无法通过设置凭据或已保存上下文完成认证
- **THEN** Workbench 展示明确错误信息，不提供 Session Token 输入框、不显示虚假空列表，也不自动创建新账号或邮箱
