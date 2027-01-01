# Mailbox Message Access Spec Delta

## Purpose

为 Platform 注册流程与 Workbench 独立邮箱服务提供一致的邮箱获取、结构化邮件列表及单封正文访问能力，沿用现有数据库字段保存上游访问句柄及必要认证上下文，使同一邮箱在持久化、缓存失效或直连接入后仍可被可靠访问。

## ADDED Requirements

### Requirement: Mailbox acquisition returns a reusable resource
邮箱服务 SHALL 通过 `acquire_mailbox()` 获取可用邮箱，返回邮箱地址、`external_id` 上游访问句柄及后续访问所需的额外上下文。临时邮箱创建与已有邮箱分配 SHALL 均使用这一契约，旧的 `get_email()` 名称 MUST 被移除。

#### Scenario: Allocate and read the same mailbox
- **WHEN** 调用方获取一个可用邮箱，并随后请求该资源的邮件列表或详情
- **THEN** 邮箱服务使用获取时确定的供应商和邮箱上下文，不重新分配其他邮箱

### Requirement: External ID follows upstream access semantics
邮箱服务 SHALL 按实际取信协议映射 `external_id`：仅有唯一 Token 时将 Token 保存为 `external_id`；同时存在独立邮箱 ID 与独立 Token 时，将 ID 保存为 `external_id`，独立认证写入现有额外 JSON；仅按 Email 读取的供应商使用邮箱地址，不强求无用途 Token。

#### Scenario: Upstream only supplies a token
- **WHEN** 上游仅提供用于定位或访问邮箱的 Token，没有另一个独立邮箱 ID
- **THEN** 该 Token 成为 `external_id`，不在额外 JSON 中重复保存通用 Token

#### Scenario: Upstream requires both ID and token
- **WHEN** 上游通过邮箱 ID 定位资源，同时通过另一个独立 Token 认证
- **THEN** 邮箱 ID 成为 `external_id`，独立认证经额外 JSON 保存并用于后续请求

#### Scenario: Upstream reads mail by address
- **WHEN** 上游通过 Email 配合已配置认证读取邮件
- **THEN** 邮箱服务使用保存的邮箱地址及配置，不因缺少无用途的邮箱 Token 而拒绝请求

### Requirement: Mailbox state uses existing persistence fields
邮箱持久化 SHALL 复用现有字段：服务会话表使用 `external_id`、`resource_value`、`context_json`；注册账号关联资源表使用 `resource_id`、`resource_value`、`credentials_json` 并记录真实注册 `provider_key`。服务 MUST NOT 新增重复的 ID/Token 专用列或修改平台账号外键 `account_id`。

#### Scenario: Restore a token-only mailbox from a service session
- **WHEN** 原客户端与内存缓存已释放，服务使用持久化会话重新访问只有 Token 的邮箱
- **THEN** 服务从会话 `external_id` 恢复 Token 并访问原邮箱，不重新创建邮箱

#### Scenario: Restore an ID-and-token mailbox from a registered account resource
- **WHEN** 服务读取已保存的注册账号关联邮箱资源，且上游需要独立 ID 与认证上下文
- **THEN** 服务从 `resource_id` 恢复邮箱 ID，从 `credentials_json` 恢复认证与路由上下文，重建客户端并访问原邮箱

### Requirement: Message list and detail are separately accessible
邮箱服务 SHALL 提供单次结构化邮件列表查询和单封邮件详情查询。列表 SHALL 返回邮件摘要（含 `id`、`subject`、`sender`、`received_at`、`preview`）及分页/完整性标记，不逐封拉取详情；详情 SHALL 返回原始纯文本和 HTML 正文（`body_text`、`body_html`），验证码或链接提取结果 MUST NOT 覆盖正文。

#### Scenario: List messages without fetching each detail
- **WHEN** 调用方查询邮箱当前邮件列表
- **THEN** 服务返回该次摘要列表及列表范围信息，不逐封请求详情接口，也不等待新邮件到达

#### Scenario: Read one selected message
- **WHEN** 调用方提交邮箱目标及列表中某封邮件的 `message_id`
- **THEN** 服务仅解析该邮箱中的目标邮件并返回其详情，不使用该标识访问其他邮箱

#### Scenario: Upstream embeds the full body in its list response
- **WHEN** 上游没有独立详情接口，但列表响应已包含邮件正文
- **THEN** 列表查询仅返回摘要字段，详情查询通过上游现有能力返回该邮件的完整正文，不伪造不存在的上游接口

### Requirement: Authentication uses configured or persisted account context
邮箱服务 SHALL 使用 Provider 静态配置提供供应商级认证，不整份复制静态凭据到邮箱资源。通过 `external_id` 直连且需要会话认证时，后端 SHALL 使用设置中的匹配凭据登录并将 Session Token 写入服务会话 `context_json`；动态创建账号产生的独立认证 SHALL 随邮箱资源保存到现有 JSON。

#### Scenario: Laoudo uses configured authentication
- **WHEN** 调用方为已配置授权信息的 Laoudo 提供 `external_id`
- **THEN** 服务使用该账号 ID 与配置中的授权信息读取邮件，不要求额外 JSON 或第二个 Token 输入

#### Scenario: Restore an automatically created MoeMail account
- **WHEN** 自动创建的 MoeMail 账号所分配邮箱在缓存清空后被再次访问
- **THEN** 服务从现有 JSON 恢复原账号认证并读取原邮箱 ID，不新注册替代账号

#### Scenario: Direct external ID access persists backend login authentication
- **WHEN** 调用方通过外部 ID 接入需要会话认证的已有邮箱，且 Provider 设置包含匹配的有效登录凭据
- **THEN** 后端完成登录并将 Session Token 写入持久化服务会话 `context_json`，保留原 `external_id`，不创建新的上游账号或邮箱

#### Scenario: Reuse the saved session after releasing the client
- **WHEN** 外部 ID 直连已保存认证，原客户端与内存缓存释放后再次读取该会话的列表或详情
- **THEN** 后端从数据库恢复 Session Token 并访问同一邮箱

#### Scenario: Renew expired authentication for the same account
- **WHEN** 已保存的 Session Token 失效且设置中仍有同一账号的有效登录凭据
- **THEN** 后端使用同一账号重新登录并更新已保存 Token 后继续读取；无法恢复匹配认证时明确失败，不创建替代账号

### Requirement: Read operations initialize authentication sessions
Freemail 和 MoeMail SHALL 在直连、会话恢复及账号资源恢复后的读取操作前初始化或复用正确的认证 Session。读取操作 MUST NOT 依赖先获取新邮箱来初始化，也 MUST NOT 在原认证恢复失败时创建新账号或新邮箱代替。

#### Scenario: Freemail direct read starts with a fresh client
- **WHEN** 调用方提供邮箱地址且 Provider 已配置有效管理员认证或账号密码，客户端尚无 HTTP Session
- **THEN** 服务先用配置认证初始化 Session 再读取该邮箱，不额外分配邮箱

#### Scenario: MoeMail direct read starts with configured credentials
- **WHEN** 调用方提供邮箱 ID 且 Provider 已配置匹配的账号密码或 session-token，客户端尚无 HTTP Session
- **THEN** 服务使用配置登录或应用会话 Token 并将所用 Session Token 持久化到服务会话 JSON 后读取指定邮箱，不创建新账号或新邮箱

#### Scenario: Restored MoeMail resource lacks usable authentication
- **WHEN** 恢复的邮箱资源既没有可用的原账号认证，也没有匹配的已配置认证
- **THEN** 服务报告访问失败，不返回虚假空列表，也不自动创建新账号

### Requirement: Empty mailbox, missing message, and failed access are distinguishable
邮件列表和详情服务 SHALL 明确区分空收件箱、目标邮件不存在、本地会话失效以及上游认证或请求失败，MUST NOT 将读取异常静默转换为空收件箱。

#### Scenario: Mailbox has no messages
- **WHEN** 上游成功响应且邮箱没有邮件
- **THEN** 列表查询成功返回空列表

#### Scenario: Requested message does not exist
- **WHEN** 调用方请求的 `message_id` 不存在于目标邮箱中
- **THEN** 详情查询返回邮件不存在错误，不返回空正文伪装成功

#### Scenario: Mailbox cannot be read
- **WHEN** 上游拒绝认证、报告邮箱不可用或请求失败
- **THEN** 调用方收到可区分于空列表的失败错误
