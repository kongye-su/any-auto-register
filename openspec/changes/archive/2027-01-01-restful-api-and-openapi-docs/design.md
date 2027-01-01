# Design

## Context

详见 `proposal.md` 中的问题背景。当前后端共有 21 个路由模块（约 118 个端点，其中 `/v1/*` 12 个、`/api/*` 106 个），全部挂载在同一 `FastAPI` 实例上（`main.py`）。现状存在三类架构问题：

1. **路由风格高度碎片化**：`api/accounts.py` 展开了 31 个平台/格式专用导入导出路由；多处使用动词路径表达删除和更新（`POST /delete`、`PATCH /toggle`、无路径 ID 的 `PUT`）；`api/system.py` 未带 `/system` 前缀；`GET /api/tasks/logs` 与 `GET /api/tasks/{task_id}` 存在静态/动态段冲突。
2. **契约缺乏类型声明**：几乎所有 `/api/*` 与多数 `/v1/*` 路由均未声明 `response_model` 和 `responses`，FastAPI 生成的 OpenAPI Schema 充斥空对象 `{}`，无法直接作为权威文档或客户端代码生成依据。
3. **内外接口混杂在同一份 OpenAPI 输出中**：外部 API Key 调用方只关心 `/v1/*` 的鉴权（`X-API-Key` / `Bearer`）、Scope、错误码与模型；项目维护者和前端需要 `/api/*` 全量参考文档。

项目处于发布前 clean-slate 重构窗口（遵循 `AGENTS.md`：不保留旧路由别名、兼容跳转或双轨接口），且 `docs/` 已纳入 Git 追踪。

## Goals / Non-Goals

**Goals:**
- 按务实 RESTful 原则（资源名词复数化、标准 HTTP 动词 CRUD、明确状态码 `200`/`201`/`202`、消除路由遮蔽）统一整理全部 `/api/*` 与 `/v1/*` 端点。
- 为所有接口补齐强类型 Pydantic 请求/响应与错误 Schema，彻底消除 OpenAPI 中的空对象响应。
- 实现「代码即真相」的双份 OAS 3.1 YAML 文档体系：`docs/openapi-v1.yaml`（外部 API Key 服务）与 `docs/openapi-api.yaml`（非 v1 项目参考），并在运行时暴露 `/v1/openapi.json` 与 `/api/openapi.json`。
- 建立可重复、确定性的导出脚本与 pytest 防漂移守卫，杜绝代码与文档脱节。

**Non-Goals:**
- 不修改 SQLite 数据库表结构或业务逻辑层（`db/`、`app/` 内部仓储实现仅在必要处配合响应结构对齐）。
- 不保留任何旧 URL 路由别名、301 重定向或旧请求体兼容垫片。
- 不在本变更中重构前端视觉布局，仅同步更新受影响的 API 调用路径、方法与参数。
- 不引入第三方文档托管站点（如 Redocly/Mintlify）；标准 OAS 3.1 YAML 可直接被 Swagger/Scalar/Postman/Apifox 导入。

## Decisions

### Decision 1: 务实 RESTful 风格边界（标准 CRUD + 明确的非 CRUD 动作资源）
- **决策**：
  - 所有标准资源增删改查严格使用复数名词 + HTTP 方法（`GET/POST /resources`、`GET/PATCH/PUT/DELETE /resources/{id}`），创建返回 `201`，异步任务入队返回 `202`。
  - 批量操作或异步作业建模为名词子资源（`POST /api/accounts/exports`、`POST /api/accounts/imports`、`POST /api/accounts/checks`、`POST /api/proxies/checks`、`POST /api/tasks/{task_id}/cancellations`、`POST /api/lifecycle/{validity-checks|token-refreshes|trial-warnings}`、`POST /v1/proxies/leases`、`POST /v1/vision/answers`）。
  - 阻塞式等待/完成操作保留清晰语义路径（`POST /v1/mailbox/accounts/{mailbox_id}/wait-code`、`wait-link`、`POST /v1/sms/activations/{id}/wait-code`、`complete`），但释放/取消资源统一采用 `DELETE /v1/sms/activations/{id}` 与 `DELETE /api/provider-workbench/sms/activations`。
- **备选方案**：将 `wait-code` 改为 `GET .../codes`（长轮询 GET）。放弃原因：GET 在反向代理/浏览器侧易被缓存或自动重试，而 `wait-code` 带 `ignore_existing` 副作用（会更新 `before_ids` 与 `result_json`），不满足 GET 的安全幂等语义，用 `POST` 更准确。

### Decision 2: 完整路由映射表（旧路径 → 新 RESTful 路径）

#### A. 对外 API Key 服务（`/v1/*`，归属 `docs/openapi-v1.yaml`）

| 域 | 现有路由 | 目标 RESTful 路由 | 状态码 |
|---|---|---|---|
| Providers | `GET /v1/providers` | `GET /v1/providers` | `200` |
| Mailbox | `POST /v1/mailbox/accounts` | `POST /v1/mailbox/accounts` | `201` |
| Mailbox | `POST /v1/mailbox/accounts/{mailbox_id}/wait-code` | `POST /v1/mailbox/accounts/{mailbox_id}/wait-code` | `200` |
| Mailbox | `POST /v1/mailbox/accounts/{mailbox_id}/wait-link` | `POST /v1/mailbox/accounts/{mailbox_id}/wait-link` | `200` |
| SMS | `POST /v1/sms/activations` | `POST /v1/sms/activations` | `201` |
| SMS | `POST /v1/sms/activations/{activation_id}/wait-code` | `POST /v1/sms/activations/{activation_id}/wait-code` | `200` |
| SMS | `POST /v1/sms/activations/{activation_id}/complete` | `POST /v1/sms/activations/{activation_id}/complete` | `200` |
| SMS | `POST /v1/sms/activations/{activation_id}/cancel` | `DELETE /v1/sms/activations/{activation_id}` | `200` |
| Captcha | `POST /v1/captcha/turnstile` | `POST /v1/captcha/turnstile` | `200` |
| Captcha | `POST /v1/captcha/image` | `POST /v1/captcha/image` | `200` |
| Proxy | `POST /v1/proxy/acquire` | `POST /v1/proxies/leases` | `200` |
| Vision | `POST /v1/vision/answer` | `POST /v1/vision/answers` | `200` |

#### B. 内部/管理端接口（`/api/*`，归属 `docs/openapi-api.yaml`）

| 模块 | 现有路由 | 目标 RESTful 路由 | 说明 |
|---|---|---|---|
| Auth | `GET /api/auth/check`, `POST /api/auth/login`, `POST /api/auth/logout` | `GET /api/auth/session`, `POST /api/auth/session` (`201`/`200`), `DELETE /api/auth/session` | 会话资源化 |
| Health | `GET /api/health`, `GET /api/ready` | 保持不变 | 补强类型模型 |
| System | `GET /api/version`, `GET /api/solver/status`, `PATCH /api/solver/settings`, `POST /api/solver/restart` | `GET /api/system/version`, `GET /api/system/solver`, `PATCH /api/system/solver`, `POST /api/system/solver/restarts` | 统一 `/api/system` 命名空间 |
| Config | `GET /api/config`, `PUT /api/config`, `GET /api/config/options` | 保持不变 | 补强类型模型 |
| Accounts | `GET/POST /api/accounts`, `GET/PATCH /api/accounts/{id}`, `GET /api/accounts/stats` | `POST /api/accounts` 改为 `201`，新增 `DELETE /api/accounts/{account_id}` | 完整 CRUD |
| Accounts Batch | `POST /api/accounts/delete` | `DELETE /api/accounts`（JSON body 传 `platform`, `ids`） | 消除动词路径 |
| Accounts Checks | `POST /api/accounts/check` | `POST /api/accounts/checks` (`202`) | 异步检测任务 |
| Accounts Export | `GET /api/accounts/export` + 19 个 `POST /api/accounts/export/*` | `GET /api/accounts/exports` + `POST /api/accounts/exports`（body 增 `format` 字段） | 20 → 2 路由 |
| Accounts Import | `POST /api/accounts/import` + 11 个 `POST /api/accounts/import/*` | `POST /api/accounts/imports`（body 统一 `platform`, `lines`/`text`） | 12 → 1 路由 |
| Platforms & Actions | `GET /api/platforms`, `GET /api/actions/{platform}`, `GET /api/actions/{platform}/capabilities`, `POST /api/actions/{platform}/{account_id}/{action_id}` | `GET /api/platforms`, `GET /api/platforms/{platform}/actions`, `GET /api/platforms/{platform}/capabilities`, `POST /api/accounts/{account_id}/actions/{action_id}` (`202`) | 归位资源层级 |
| OAuth | `POST /api/oauth/grok` | `POST /api/platforms/grok/oauth-tasks` (`202`) | 归位平台任务 |
| Tasks & Logs | `GET /api/tasks`, `POST /api/tasks/register`, `GET /api/tasks/{id}`, `POST /api/tasks/{id}/cancel`, `POST /api/tasks/delete`, `GET /api/tasks/{id}/events`, `GET /api/tasks/{id}/logs/stream`, `GET /api/tasks/logs` | `GET /api/tasks`, `POST /api/tasks` (`201`), `GET /api/tasks/{task_id}`, `DELETE /api/tasks/{task_id}`, `DELETE /api/tasks`, `POST /api/tasks/{task_id}/cancellations`, `GET /api/tasks/{task_id}/events`, `GET /api/tasks/{task_id}/events/stream`, `GET /api/task-logs` | 消除 `/tasks/logs` 遮蔽 |
| Proxies | `GET/POST /api/proxies`, `POST /api/proxies/bulk`, `DELETE /api/proxies/invalid`, `DELETE /api/proxies`, `DELETE /api/proxies/{id}`, `PATCH /api/proxies/{id}/toggle`, `POST /api/proxies/check` | `GET /api/proxies`, `POST /api/proxies` (`201`), `POST /api/proxies/batch` (`201`), `PATCH /api/proxies/{proxy_id}`（显式 `is_active`）, `DELETE /api/proxies/{proxy_id}`, `DELETE /api/proxies?status=invalid`, `POST /api/proxies/checks` (`202`) | 幂等更新与查询过滤删除 |
| Provider Defs | `GET /api/provider-definitions`, `GET .../drivers`, `POST/PUT /api/provider-definitions`, `DELETE .../{id}` | `POST` 返回 `201`，`PUT /api/provider-definitions/{definition_id}` 补路径 ID | 资源 ID 入路径 |
| Provider Settings | `GET/POST/PUT /api/provider-settings`, `DELETE .../{id}`, `POST .../test`, `GET .../instant-mail-domains` | `POST` 返回 `201`，`PUT /api/provider-settings/{definition_id}`，`POST /api/provider-settings/tests`，`GET /api/providers/mailbox/instant-mail/domains` | 分离驱动专用查询 |
| SMS Helpers | `/api/sms/{herosms\|smsbower}/{countries,services,balance,prices,top-countries,best-country}` | `/api/providers/sms/{provider_key}/{countries,services,balance,prices,top-countries,best-country}`（统一路由或按能力收敛） | 归位 `/api/providers/sms/*` |
| Lifecycle | `GET /api/lifecycle/{status,settings}`, `PATCH .../settings`, `POST .../{check,refresh,warn}` | `POST /api/lifecycle/validity-checks`, `POST /api/lifecycle/token-refreshes`, `POST /api/lifecycle/trial-warnings`（其余保持） | 动词转名词子资源 |
| Stats | `GET /api/stats/{overview,by-platform,by-day,by-proxy,errors}` | 保持不变 | 补强类型模型 |
| API Keys & Audit | `GET/POST /api/api-keys`, `PATCH/DELETE /api/api-keys/{key_id}`, `GET /api/provider-api/{stats,logs,sessions}`, `DELETE /api/provider-api/logs` | 保持路径不变，`POST /api/api-keys` 改为 `201` | 已符合 RESTful，补强类型模型 |
| Workbench | `/api/provider-workbench/{providers,account-resources,mailbox/allocate,mailbox/wait-*,sms/rent,sms/wait-code,sms/complete,sms/cancel}` | `POST .../mailbox/accounts` (`201`), `POST .../sms/activations` (`201`), `DELETE .../sms/activations`（其余保持） | 与 `/v1` 资源命名对齐 |

### Decision 3: 双 OpenAPI 3.1 文档生成架构（代码即真相）
- **决策**：新增 `api/openapi.py`（纯 `api` 层模块，符合 `test_architecture_layers.py` 分层约束），基于 FastAPI 内置 `get_openapi` 从主 `app.routes` 按路径前缀拆出两份独立 OAS 3.1.0 文档：
  - `build_v1_openapi(app)`：仅包含 `/v1/*` 路由；注入 `ApiKeyAuth`（`apiKey` in header `X-API-Key`）和 `BearerApiKeyAuth`（`http` scheme `bearer`）；为所有操作声明对应 Scope 描述、`X-Request-Id` 响应头以及 `V1ErrorResponse` 错误响应集合。
  - `build_api_openapi(app)`：仅包含 `/api/*` 路由；注入 `SessionCookieAuth`（`apiKey` in cookie `_auth`）与 `SessionBearerAuth`（`http` scheme `bearer`）；公开端点（`/api/health`、`/api/ready`、`/api/auth/session`）设为 `security: []`，其余管理端点绑定管理鉴权方案。
- **运行时暴露**：
  - `GET /v1/openapi.json`：直接在 `main.py` 注册并绕过 `V1GatewayMiddleware` 的 API Key 校验与调用日志记录（免鉴权读取接口契约，且不含任何敏感信息或 `/api/*` 路由）。
  - `GET /api/openapi.json`：暴露内部管理接口 OpenAPI 3.1 JSON（当开启 `APP_PASSWORD` 时受 `AuthMiddleware` 保护，防止向未登录公网用户暴露内部管理面）。
  - 保留 FastAPI 默认 `/docs`（可指向 `/api/openapi.json` 或聚合文档），可选额外提供 `/v1/docs` 指向 `/v1/openapi.json`。
- **静态导出与防漂移**：
  - 新增 `scripts/export_openapi.py`（使用 `PyYAML` `yaml.safe_dump(..., sort_keys=False, allow_unicode=True)`）输出确定性的 `docs/openapi-v1.yaml` 与 `docs/openapi-api.yaml`。
  - 新增 `tests/test_openapi_docs.py`：在 CI/本地 `pytest` 中实时调用 `build_v1_openapi` 与 `build_api_openapi`，并与磁盘上的 `docs/openapi-v1.yaml`、`docs/openapi-api.yaml` 做结构等价断言，同时校验每个 JSON 端点均具备非空响应 Schema、无路径交叉泄漏、无路由遮蔽。
- **备选方案**：手工编写两份静态 YAML。放弃原因：接口超过 80 个，手工维护几乎必然与代码脱节；而借助 FastAPI + Pydantic 自动导出 + pytest 防漂移，既能产出高质量可读 YAML，又能保证 100% 与实现一致。

### Decision 4: Pydantic 响应模型组织方式
- **决策**：在 `api/schemas/` 目录或各路由模块内定义清晰的 Pydantic `BaseModel` 响应/请求模型（不跨层污染 `app/` 或 `db/`，严格遵守 `test_architecture_layers.py`：`api` 仅依赖 `api` 和 `app`）。公共结构（如分页包 `PaginatedResponse[T]`、`OkResponse`、`DeletedCountResponse`、`ErrorDetail`、`V1ErrorResponse`）提取到 `api/schemas.py` 复用。

### Decision 5: `DELETE` 带请求体的兼容性处理
- **决策**：批量删除端点 `DELETE /api/accounts`、`DELETE /api/tasks`、`DELETE /api/provider-workbench/sms/activations` 在 FastAPI 中使用 Pydantic Body（浏览器 `fetch(..., { method: 'DELETE', body: JSON.stringify(...) })` 与 httpx/curl 均原生支持），并在 OAS 3.1 中规范声明 `requestBody`。单资源删除使用路径 ID（`DELETE /api/accounts/{account_id}`、`DELETE /api/tasks/{task_id}`、`DELETE /api/proxies/{proxy_id}`、`DELETE /v1/sms/activations/{activation_id}`）无 body。

## Risks / Trade-offs

- **[Risk] 一次性变更数十个路由导致前端个别页面遗漏更新** → **Mitigation**: 按模块逐步迁移，并在测试中补充静态扫描或前端接口对照校验（扫描 `frontend/src/` 内所有 `apiFetch`/`apiDownload`/`EventSource` 路径确保 100% 命中 `docs/openapi-api.yaml` 中的有效路径与方法）。
- **[Risk] 与在途变更 `refactor-task-tables` 的潜在冲突** → **Mitigation**: 本变更不改动任何数据库表结构与 `db/` schema，仅调整 `api/` 路由、模型与前端调用；合并时冲突面局限于 `api/task_logs.py` / `api/stats.py` 路由层。
- **[Risk] `GET /v1/openapi.json` 被 `V1GatewayMiddleware` 拦截或误记入 `api_call_logs`** → **Mitigation**: 在 `V1GatewayMiddleware` 与 `is_v1_path` 中明确放行 `/v1/openapi.json`（及可选 `/v1/docs`），并编写专门测试用例验证其免 Key 访问且不写入调用日志。
- **[Risk] `PyYAML` 为新增直接依赖** → **Mitigation**: 在 `requirements.txt` 中明确添加 `pyyaml>=6.0`（轻量纯/C 扩展标准库，几乎零风险）。
- **[Risk] `DELETE` 请求携带 JSON body 在部分极简代理工具上被剥离** → **Mitigation**: 本项目管理端由同源浏览器直连 FastAPI，`fetch` 完整支持 `DELETE` body；对于 `/v1/*` 外部接口，所有 `DELETE` 端点（`DELETE /v1/sms/activations/{activation_id}`）均不依赖 body，保证外部网关和 CDN 最大兼容性。

## Migration Plan

1. **阶段 1 — 公共 Schema 与 OpenAPI 基础设施**：补齐 `pyyaml` 依赖、建立 `api/schemas.py` 与 `api/openapi.py`、新增 `scripts/export_openapi.py` 与 `tests/test_openapi_docs.py` 骨架。
2. **阶段 2 — `/v1/*` 对外接口对齐与强类型化**：更新 `api/provider_v1.py` 路由/状态码/响应模型、放行 `/v1/openapi.json`、同步更新 `tests/test_provider_v1_api.py` 与 `tests/test_api_keys.py`。
3. **阶段 3 — `/api/*` 管理接口分域 RESTful 重构与强类型化**：按域完成 Auth、System、Accounts、Platforms/Actions/OAuth、Tasks/Task-Logs、Proxies、Providers/SMS、Lifecycle、Config/Stats/Health、API Keys/Workbench 的路由收敛与响应模型补全，同步更新后端测试。
4. **阶段 4 — 前端全量适配**：同步更新 `frontend/src/` 与 `frontend/test/` 中所有变更路径、HTTP 方法与请求体，运行 `npm run lint`、`npm test`、`npm run build`。
5. **阶段 5 — 导出 OAS 文档与全量防漂移验证**：运行 `scripts/export_openapi.py` 生成 `docs/openapi-v1.yaml` 与 `docs/openapi-api.yaml`，执行全量 `pytest`（含架构分层测试、路由遮蔽检查、OpenAPI 3.1 合法性与防漂移校验）。
