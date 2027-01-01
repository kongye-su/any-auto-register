# Proposal

## Why

当前项目的后端 HTTP 接口在快速迭代中积累了大量非 RESTful 风格设计：`/api/accounts` 存在 31 个按平台/格式拆散的 `POST /export/*` 和 `POST /import/*` 路由，多处删除/更新使用动词路径（`POST /api/accounts/delete`、`POST /api/tasks/delete`、`PATCH /api/proxies/{id}/toggle`、`PUT /api/provider-settings` 缺少路径 ID），`GET /api/tasks/logs` 甚至因路径设计冲突被 `/api/tasks/{task_id}` 遮蔽，且绝大多数接口返回无类型 `dict` 导致 FastAPI 自动生成的 OpenAPI 响应 Schema 几乎为空。同时，项目尚无正式提交到 `docs/` 的 OpenAPI Specification (OAS 3.1) 接口文档，外部 API Key 调用方与内部开发缺少权威契约参考。

结合项目发布前允许不保留向后兼容的重构窗口，需要一次性按 RESTful 规范统一整理全部 `/api/*` 与 `/v1/*` 接口、补齐强类型 Pydantic 模型，并建立「代码即真相」的两类 OAS 3.1 文档体系。

## What Changes

- **BREAKING** **统一按 RESTful 规范整理非 `/v1` 管理端接口（`/api/*`）**：
  - 认证会话：将 `GET /api/auth/check`、`POST /api/auth/login`、`POST /api/auth/logout` 收敛为 `GET/POST/DELETE /api/auth/session`。
  - 账号域：将 19 个 `POST /api/accounts/export/*` + `GET /api/accounts/export` 收敛为 `POST /api/accounts/exports`（统一格式/平台/筛选参数）与 `GET /api/accounts/exports`；将 12 个 `POST /api/accounts/import/*` 收敛为 `POST /api/accounts/imports`；将 `POST /api/accounts/delete` 改为 `DELETE /api/accounts` 与 `DELETE /api/accounts/{account_id}`；将 `POST /api/accounts/check` 改为 `POST /api/accounts/checks`。
  - 平台动作与 OAuth：将 `/api/actions/{platform}/*` 与 `/api/oauth/grok` 归位为资源嵌套路径（`GET /api/platforms/{platform}/actions`、`GET /api/platforms/{platform}/capabilities`、`POST /api/accounts/{account_id}/actions/{action_id}`、`POST /api/platforms/grok/oauth-tasks`）。
  - 任务与任务日志：将 `POST /api/tasks/register` 改为 `POST /api/tasks`（创建任务返回 `201`）；`POST /api/tasks/delete` 改为 `DELETE /api/tasks` 与 `DELETE /api/tasks/{task_id}`；将独立资源 `GET /api/tasks/logs` 迁出为 `GET /api/task-logs`；将 SSE 流统一为 `GET /api/tasks/{task_id}/events/stream`。
  - 代理池：合并 `POST /api/proxies` 与 `POST /api/proxies/bulk`（或保留批量资源创建 `POST /api/proxies/batch`），将 `DELETE /api/proxies/invalid` 收敛为 `DELETE /api/proxies?status=invalid`，将 `PATCH /api/proxies/{proxy_id}/toggle` 改为幂等 `PATCH /api/proxies/{proxy_id}`（显式传 `is_active`），将 `POST /api/proxies/check` 改为 `POST /api/proxies/checks`。
  - Provider 定义与配置：为 `PUT /api/provider-definitions/{definition_id}` 与 `PUT /api/provider-settings/{definition_id}` 补齐路径资源 ID，`POST` 创建返回 `201`，测试接口改为 `POST /api/provider-settings/tests`，将驱动特定接口 `GET /api/provider-settings/instant-mail-domains` 迁至 `GET /api/providers/mailbox/instant-mail/domains`。
  - 系统、生命周期与 SMS 查询：将 `api/system.py` 统一挂载到 `/api/system/*`（`GET /api/system/version`、`GET/PATCH /api/system/solver`、`POST /api/system/solver/restarts`）；生命周期手动触发收敛为名词子资源（`POST /api/lifecycle/validity-checks`、`POST /api/lifecycle/token-refreshes`、`POST /api/lifecycle/trial-warnings`）；SMS 辅助查询统一路径结构 `/api/sms/{provider}/...`；服务工作台对齐资源化路径（`POST /api/provider-workbench/mailbox/accounts`、`POST /api/provider-workbench/sms/activations`、`DELETE /api/provider-workbench/sms/activations` 等）。
- **BREAKING** **对齐对外 `/v1/*` API Key 服务接口的 RESTful 细节**：
  - 资源创建端点 `POST /v1/mailbox/accounts` 与 `POST /v1/sms/activations` 统一返回 `201 Created`。
  - SMS 取消释放从 `POST /v1/sms/activations/{activation_id}/cancel` 调整为 `DELETE /v1/sms/activations/{activation_id}`。
  - 无状态资源获取端点 `POST /v1/proxy/acquire` 规范为 `POST /v1/proxies/leases`，`POST /v1/vision/answer` 规范为 `POST /v1/vision/answers`。
  - 统一所有 `/v1/*` 端点的强类型 Pydantic 请求/响应与错误模型。
- **建立「代码即真相」的双文档 OAS 3.1 体系**：
  - 为全部 `/v1/*` 与 `/api/*` 路由补齐强类型 Pydantic `response_model`、HTTP 状态码声明、安全方案与 `responses` 错误定义。
  - 拆分运行时 OpenAPI JSON 端点（`/v1/openapi.json` 与 `/api/openapi.json`，同时保留聚合或文档入口）并编写导出脚本 `scripts/export_openapi.py`。
  - 在 `docs/` 下生成并纳入 Git 追踪的两份独立 OAS 3.1 YAML 文档：
    - `docs/openapi-v1.yaml`：面向外部集成方的 `/v1/*` API Key 服务接口文档。
    - `docs/openapi-api.yaml`：面向项目维护与前端开发的非 `/v1`（`/api/*`）全量参考文档。
  - 新增自动化防漂移测试，确保 `docs/openapi-v1.yaml` 与 `docs/openapi-api.yaml` 始终与 FastAPI 代码定义一致且通过 OpenAPI 3.1 校验。
- **同步更新前端调用与全量测试**：
  - 同步更新 `frontend/src/` 内所有受影响的 API 路径、HTTP 方法与请求体，不保留任何旧路由别名或兼容层。

## Capabilities

### New Capabilities
- `management-restful-api`: 规范全部非 `/v1` 管理端接口（`/api/*`）的 RESTful 资源路径、HTTP 动词、状态码、错误结构与强类型响应契约。
- `openapi-documentation`: 规范代码驱动的双份 OAS 3.1 YAML 文档（`docs/openapi-v1.yaml` 与 `docs/openapi-api.yaml`）、分域运行时 OpenAPI JSON 端点及防漂移校验机制。

### Modified Capabilities
- `app-auth-session`: 将认证端点由动词路径（`/api/auth/check`、`/api/auth/login`、`/api/auth/logout`）改为 RESTful 会话资源 `GET/POST/DELETE /api/auth/session`，并同步更新 SSE 日志流路径引用。
- `provider-v1-services`: 将 `/v1/*` 资源创建状态码统一为 `201 Created`，将 SMS 取消改为 `DELETE /v1/sms/activations/{id}`，规范代理与视觉路径（`/v1/proxies/leases`、`/v1/vision/answers`）并要求完整类型化 Schema。
- `provider-api-console`: 同步更新服务工作台 `/api/provider-workbench/*` 路由至资源化路径并与前端工作台对齐。

## Impact

- **后端路由与模型**：`main.py` 及 `api/` 目录下全部 21 个路由模块（新增集中/分域 Pydantic 响应模型，移除重复导出的数十个路由）。
- **文档与脚本**：新增 `scripts/export_openapi.py`、`docs/openapi-v1.yaml`、`docs/openapi-api.yaml`（可能引入 `PyYAML` 依赖用于规范化 YAML 输出，需确认 `requirements.txt`）。
- **前端代码**：`frontend/src/lib/`、`frontend/src/pages/`、`frontend/src/components/` 中所有调用已变更 `/api/*` 路由的组件与单元测试 `frontend/test/`。
- **测试套件**：`tests/` 中涉及 `/api/*` 与 `/v1/*` 路由的集成测试，以及新增的 OpenAPI 3.1 合法性与防漂移测试。
- **既有在途变更协同**：与在途变更 `refactor-task-tables` 均涉及 `api/task_logs.py` 与 `api/stats.py`，归档顺序需留意合并冲突；本变更不改动数据库表结构。
