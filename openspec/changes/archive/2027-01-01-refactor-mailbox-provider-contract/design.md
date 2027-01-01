# Design

## Context

动机与范围见 `proposal.md`。本设计基于当前重构分支 `refactor/provider-base`（`main@592d51a`，已含 RESTful API 与 OpenAPI 规范），并已核对远程 `origin/main@c6a4e71` 上尚未合入的三项相关提交：

- `9a52024`: `providers/mailbox/instant_mail.py` 按账号元数据或域名动态路由四种后端；
- `ddbfb1b`: `app/providers/provider_service.py` 暴露 `_MAILBOX_DIRECT_FIELDS`、`_MAILBOX_EXTERNAL_ID_LABELS`、`list_workbench_providers()`，并移除直连 `extra`；
- `1f8cb2c`: `frontend/src/pages/ProviderWorkbench.tsx` 与 `frontend/src/lib/provider-api.ts` 按 `direct_fields` 动态展示输入框并移除手写 `extra`。

当前代码库存在四个已确认问题，需在本变更中系统性解决：

1. **驱动基类无结构化浏览契约**：`providers/mailbox/base.py` 仅有 `get_email()`、`get_current_ids()`、私有 `_fetch_messages() -> list[tuple[str, str]]`（把主题/正文/验证码拼成单字符串）及阻塞轮询 `wait_for_code()` / `wait_for_link()`。
2. **注册资源持久化丢失凭据且 key 错位**：`platforms/base.py` 的 `_attach_identity_metadata()` 写入 `account_provider_resources` 时只读 `provider_resource["credentials"]`，但 MoeMail/Laoudo/Freemail/DuckMail 等驱动将凭据放在 `provider_account["credentials"]`，导致 `credentials_json` 落库为空 `{}`；同时驱动里的 `provider_name` 为简称（如 `"moemail"`、`"tempmail_lol"`），与注册表真实 `provider_key`（如 `"moemail_api"`、`"tempmail_lol_api"`）不一致。
3. **两个驱动读取前未初始化 HTTP Session**：`FreemailMailbox` 与 `MoeMailMailbox` 在 `__init__` 时将 `_session = None`，仅 `get_email()` 会初始化 Session；直连或缓存失效后重建客户端直接读取会触发空对象异常，且 `MoeMailMailbox._ensure_session()` 在缺失配置时会错误触发 `_register_and_login()` 注册新账号。
4. **Workbench 仍停留在等待验证码模式**：`api/provider_workbench.py` 与 `ProviderWorkbench.tsx` 暴露并调用 `wait-code` / `wait-link`，直连目标用完即扔未持久化后端登录所得 Session Token。

## Goals / Non-Goals

**Goals:**

- 定义统一的邮箱公共契约与结构化邮件摘要/详情/分页模型，供 Platform 注册等待与 Workbench 按需浏览共同复用。
- 复用现有数据库表结构，打通“分配/直连 → 持久化 → 清缓存/释放客户端 → 重建读取”的单一路径。
- 修复 Freemail、MoeMail 认证 Session 初始化缺陷与注册资源凭据丢失缺陷。
- 整合远程 `direct_fields` 与 Instant Mail 资源路由改动，并将 Workbench 邮箱区切换为“获取/绑定 → 列表 → 单封详情”交互。

**Non-Goals:**

- 不在本轮为公开 `/v1` API 新增邮件列表或详情端点（`api/provider_v1.py` 仅同步内部对 `acquire_mailbox()` 与统一持久层的调用，保持现有 `/v1/mailbox/accounts`、`wait-code`、`wait-link` 行为不变）。
- 暂缓 Instant Mail 按四种后端动态调整直连输入框、字段标签与必填校验；保留其现有输入及校验行为，不受通用全必填规则覆盖。
- 不做历史数据迁移、旧方法名别名、旧路由兼容或新旧 JSON 格式回退读取（遵循 `AGENTS.md` 无向后兼容政策）。
- 不涉及邮件发送、附件下载、删除/清空邮件、已读状态、邮箱续期或其他 Provider 类型重构。

## Decisions

### 1. 邮箱公共契约与结构化邮件数据模型

在 `providers/mailbox/base.py` 中直接以 `@dataclass` 定义结构化模型（不引入外部依赖），`BaseMailbox` 继续表示供应商客户端、各操作显式接收 `MailboxAccount`（保留“一个供应商客户端服务多个邮箱”的模型）：

```python
@dataclass
class MailboxAccount:
    email: str
    external_id: str = ""
    extra: dict = field(default_factory=dict)

@dataclass
class MailboxMessageSummary:
    id: str
    subject: str = ""
    sender: str = ""                # 避开 Python 保留字 from
    received_at: str | None = None  # 统一 ISO-8601 字符串，上游缺失时为 None
    preview: str = ""

@dataclass
class MailboxMessageDetail(MailboxMessageSummary):
    to: str = ""                    # 收件人，供别名/转发邮箱（Outlook/DDG）使用
    body_text: str = ""
    body_html: str = ""
    metadata: dict = field(default_factory=dict)  # 如 freemail/moemail 自带 verification_code

@dataclass
class MailboxMessagePage:
    items: list[MailboxMessageSummary] = field(default_factory=list)
    has_more: bool = False
    next_cursor: str | None = None
    is_complete: bool = True        # 受限上游仅返回最近 N 条时标 False

class MailboxMessageNotFoundError(LookupError):
    pass
```

`BaseMailbox` 目标方法集合：

| 方法 | 职责与语义 |
| --- | --- |
| `acquire_mailbox() -> MailboxAccount` | 创建临时邮箱或分配已有邮箱，**BREAKING** 替代 `get_email()` |
| `list_messages(account, *, limit=20, cursor=None) -> MailboxMessagePage` | 单次拉取摘要列表，不轮询、不逐封拉取详情；上游失败直接抛错 |
| `get_message(account, message_id) -> MailboxMessageDetail` | 按需读取单封详情与原始正文；目标邮件不存在抛 `MailboxMessageNotFoundError` |
| `get_current_ids(account) -> set[str]` | 保留，供注册流程建立旧邮件快照；需覆盖足够窗口避免受限首页误漏历史邮件 |
| `wait_for_code(account, keyword="", timeout=120, before_ids=None, code_pattern=None) -> str` | 保留参数与用途；内部复用 `list_messages()` + 必要时 `get_message()`，优先读取 `detail.metadata.get("verification_code")` 再做正则提取 |
| `wait_for_link(account, keyword="", timeout=120, before_ids=None) -> str` | 保留参数与用途；内部复用 `list_messages()` + `get_message()` |
| `on_registration_event(account, event) -> list[str]` | 保留默认空实现及 Outlook 标签委托 |

**替代方案评估**：曾考虑把等待方法移出 `BaseMailbox` 或引入绑定单邮箱的 `MailboxSession` 类，但会破坏 Platform 现有调用协议并增加第二套抽象；保留 `BaseMailbox` + 显式传 `MailboxAccount` 最简洁。

### 2. 上游句柄规则与持久化额外 JSON 正式格式

主句柄规则优先于上游字段命名：
1. **仅有唯一 Token**（TempMail LOL、TempMail Web、DuckMail、Instant Mail `temp-mail`）：`external_id = Token`，不重复存通用 `token`。
2. **同时有独立 ID 与独立认证**（MoeMail、Laoudo）：`external_id = 邮箱/账号 ID`；其中 Laoudo 的 `laoudo_auth` 来自静态配置无需落库，MoeMail 的 `session_token`（及自动创建账号时的登录凭据）写入额外 JSON。
3. **仅按 Email 取信**（Aitre、CFWorker Admin、Freemail、Instant Mail `temp-mail-io`、Outlook Email、DDG Email）：使用 `email`；Outlook 等有标签用途的 `external_id` 按需保留，不强求 Token。
4. **静态配置不整份复制**：API Key、管理员 Token、账号密码等供应商级配置继续从 Provider settings 读取。

现有数据库表映射（不新增列，不改 `account_provider_resources.account_id` 外键）：

| 目标语义 | 内存契约 | `provider_sessions` | `account_provider_resources` |
| --- | --- | --- | --- |
| 上游访问句柄 | `MailboxAccount.external_id` | `external_id` | `resource_id` |
| 邮箱地址 | `MailboxAccount.email` | `resource_value` | `resource_value` |
| 真实供应商键 | `extra["mailbox_provider_key"]` | `provider_key` | `provider_key`（统一写真实注册 key，如 `moemail_api`） |
| 额外访问上下文 | `MailboxAccount.extra` | `context_json` | `credentials_json` |

**额外 JSON 正式结构（单一规范格式，无旧格式兼容回退）**：

```json
{
  "mailbox_provider_key": "moemail_api",
  "auth": {
    "session_token": "<仅动态生成或后端登录取得的会话认证>",
    "username": "<仅自动注册账号时保留>",
    "password": "<仅自动注册账号时保留>"
  },
  "metadata": {
    "service": "HD",
    "domain": "example.com",
    "created_at_ms": 1735689600000
  }
}
```

- `auth` 仅在确实存在非静态认证上下文时写入（无则省略该键）。
- `metadata` 仅存驱动恢复所需的非敏感路由/查询字段（Instant Mail 后端与域名、Testmail 起始时间戳、Outlook 主邮箱/别名关系、Generic HTTP 管道变量）。
- `provider_sessions.context_json` 固定为 `{"extra": <标准上下文>, "before_ids": [...]}`。
- `account_provider_resources.credentials_json` 直接保存 `<标准上下文>`。
- 在 `app/providers/provider_service.py` 中收口一套公共序列化/反序列化辅助函数，供注册落库（`platforms/base.py`）、会话恢复（`_load`）与账号资源恢复（`_account_resource_mailbox`）共用。

### 3. 13 个具体驱动协议矩阵与 Freemail / MoeMail 修复方案

| 驱动 | `external_id` 语义 | 列表/详情模式 | 需保留的上下文 |
| --- | --- | --- | --- |
| TempMail LOL、TempMail Web | 唯一 Token | 列表含正文（详情复用列表查询） | 无额外 auth |
| DuckMail | 唯一 Token | 独立列表 + 独立详情接口 | 如需重登保留自动账号信息 |
| Aitre、CFWorker Admin、Freemail | 空或按需（取信用 `email`） | 列表含正文 | 静态配置；Freemail 读前初始化 Session |
| Instant Mail (`temp-mail` / `temp-mail-io` / `HD` / `HD_GMAIL`) | 按各后端原协议（Token / 空 / ID） | 独立列表 + 独立详情接口 | `metadata` 中的 `service` / `domain` |
| Laoudo | `accountId` | 列表含正文 | 静态配置 `laoudo_auth` |
| MoeMail | 邮箱 ID | 列表含正文 | `auth.session_token`（自动账号含原账号凭据） |
| Testmail | `tag` | 列表含正文 | 静态配置 + `metadata.created_at_ms` |
| Outlook Email | 账号 ID（标签用；取信用 `email`） | 列表/详情接口 | 静态配置 + 别名/主邮箱关系 |
| DDG Email | 别名（取信用转发目标/IMAP） | 委托 CFWorker 或 IMAP | 静态转发/IMAP 配置 |
| Generic HTTP | 管道变量 | 管道 `list_emails` + 可选 `get_detail` | `metadata` 管道变量 + 静态认证 |

**Freemail 修复**：抽取 `_ensure_session()`，在 `list_messages()`、`get_message()`、`get_current_ids()` 执行前调用；若 `self._session is None`，按已配置 `admin_token` 或 `username/password` 初始化并复用 Session；缺少配置或登录失败直接抛异常，绝不调用 `/api/generate`。

**MoeMail 修复**：抽取 `_ensure_read_session(account)`，仅用于读取路径：
1. 若 `account.extra.get("auth", {}).get("session_token")` 存在，应用该 Token 重建 Session；
2. 否则若配置了 `session_token` 或 `username/password`，使用配置登录/应用 Token，并把最新 `session_token` 回写到 `account.extra["auth"]["session_token"]` 供服务层持久化；
3. 若会话 Token 失效（401/403）且存在同账号凭据（优先 `account.extra["auth"]` 中的自动账号凭据，其次配置的同账号凭据），仅允许用同一账号重登并更新 `account.extra["auth"]["session_token"]`；
4. 若既无有效 Token 也无匹配登录凭据，直接抛出认证失败异常，**严禁调用 `_register_and_login()` 创建新账号**。

### 4. Workbench API、直连字段校验与错误映射

基于 `api/provider_workbench.py`（管理端鉴权，无 `/v1` API Key），**移除** `/mailbox/wait-code` 与 `/mailbox/wait-link`，定稿如下端点：

| 方法与路径 | 状态码 | 用途与请求/响应要点 |
| --- | --- | --- |
| `GET /api/provider-workbench/providers` | `200` | 调用 `provider_service.list_workbench_providers()`，返回 `driver_type`、`direct_fields`、`external_id_label` |
| `GET /api/provider-workbench/account-resources` | `200` | 保留，仅返回非敏感元数据 |
| `POST /api/provider-workbench/mailbox/accounts` | `201` | 保留，调用 `acquire_mailbox()` 分配新邮箱并创建持久化会话 |
| `POST /api/provider-workbench/mailbox/sessions` | `201` | 新增：外部直连绑定已有邮箱（传 `provider_key` + `email`/`external_id`）。按 `direct_fields` 校验；需要会话登录的供应商由后端登录并将 `session_token` 持久化至 `provider_sessions.context_json`，返回 `MailboxAccount`（含可复用 `session_id`）。**不自动拉邮件列表，不调用 `acquire_mailbox()`** |
| `POST /api/provider-workbench/mailbox/messages` | `200` | 新增：传三选一目标（`session_id` / `account_resource_id` / `provider_key`+直连字段）及可选 `limit`、`cursor`，返回 `MailboxMessageListResponse`（`items`、`has_more`、`next_cursor`、`is_complete`、`session_id`、`provider_key`、`email`） |
| `POST /api/provider-workbench/mailbox/messages/detail` | `200` | 新增：传同一三选一目标 + `message_id`，返回 `MailboxMessageDetailResponse`（`id`、`subject`、`sender`、`to`、`received_at`、`preview`、`body_text`、`body_html`） |

**为什么列表与详情用 `POST` 而非 `GET` query**：直连目标中的 `external_id` 可能是敏感 Bearer/JWT Token，放入 `POST` JSON Body 可避免泄漏到 URL 与访问日志，同时使三类目标复用同一 Pydantic 目标模型。

**直连字段校验规则**：
- 复用远程 `_MAILBOX_DIRECT_FIELDS` 唯一声明，不建平行注册表；
- 对**非 `instant_mail_api`** 供应商：声明的所有字段全部必填（声明两个字段时 `email` 与 `external_id` 必须同时非空），前后端一致校验；
- 对 **`instant_mail_api`**（暂缓项）：保留现有输入框、标签与“至少提供 `email` 或 `external_id` 之一”的校验行为，并加回归测试防止被通用规则误收紧。

**错误状态码映射**（复用并补充 `api/provider_workbench.py` 的 `_ERROR_STATUS`）：
- `400`：目标参数冲突（非三选一）、缺少必填 `direct_fields`、`limit` 非法；
- `404`：本地 `session_id` 不存在或已过期、`account_resource_id` 不存在、或目标 `message_id` 在该邮箱中不存在（新增 `ProviderMessageNotFoundError` / 复用 `ProviderHandleNotFoundError` 并附明确 message 区分本地会话与邮件不存在）；
- `501`：供应商不支持该操作；
- `502`：上游认证失败、登录失败、配置凭据缺失/被拒、上游邮箱失效或上游请求异常（绝不伪装为 `200` 空列表）；
- `503`：供应商未启用或不可用；
- `504`：上游请求超时。

### 5. 前端 Workbench 浏览交互与安全呈现

- 邮箱区流程固定为：**获取邮箱 / 选择已有会话 / 选择账号资源 / 外部直连绑定 → 点击“获取邮件 / 刷新邮件” → 点击单封邮件查看详情**。
- 空闲时不设轮询定时器；列表渲染不触发批量详情请求；分页仅在 `has_more === true` 时显示“加载更多”，当 `is_complete === false` 时在 UI 提示仅显示最近窗口邮件。
- 使用请求序号或 `AbortController` 跟踪在途列表/详情请求：切换供应商、目标来源或邮箱时立即清空当前邮件列表与选中详情，丢弃过期响应。
- HTML 正文展示复用安全隔离渲染方式（如沙箱 `iframe` `sandbox=""` + `srcDoc` 或严格 XSS 清洗），确保邮件中的 `<script>`、事件处理器与外部主动脚本不会在控制台上下文执行；无 HTML 时回退渲染纯文本。

## Risks / Trade-offs

- **本地 `592d51a` 与远程 `c6a4e71` 分叉合并冲突** → 任务 1.3 优先仅合入 `9a52024`、`ddbfb1b`、`1f8cb2c` 三项精确改动，手动保留本地 RESTful 路由与 OpenAPI 类型定义，并用对应单测立刻验证。
- **`external_id` 本身可能是敏感访问 Token** → 沿用 POST Body 传参、现有日志脱敏规则与 `GET /api/provider-api/sessions` 不回传原始 `context_json` 的约定，禁止将其视为普通非敏感 ID 打印。
- **动态账号认证（MoeMail 等）仅靠内存会话极易重启失效** → 所有持久化测试强制执行“清空 `_cache` + 释放原驱动实例”的冷恢复断言。
- **共用/转发收件箱（Outlook 别名、DDG 转发）可能读到其他别名邮件** → 列表与详情严格沿用现有驱动的收件人/别名过滤逻辑，不扩大原有读取范围。
- **无独立详情接口的上游在点击详情时会再次请求列表接口** → 保持单次按需触发语义，不为了优化而私自缓存跨用户数据或改变列表职责。

## Migration Plan

1. 按 `tasks.md` 顺序实施：先整合远程三项提交（1.3）→ 公共契约（2.x）→ 13 驱动与 Bug 修复（3.x）→ Platform 调用链与持久化恢复（4.x）→ 服务层/Workbench API/OpenAPI（5.x）→ Workbench 前端（6.x）→ 跨层全量验证（7.x）。
2. 不新增数据库表或列，不编写历史数据迁移脚本；本地开发环境如有旧格式测试数据可直接重建测试库。
3. 回滚策略：按提交回退 `refactor/provider-base` 上的实现提交即可，不引入双轨兼容代码。
