# Tasks

## 1. OpenAPI 基础设施与公共 Schema

- [x] 1.1 在 `requirements.txt` 中添加 `pyyaml>=6.0`，新增 `api/schemas.py` 定义公共 Pydantic 模型（分页、通用操作结果、管理端错误 `ErrorDetail`、外部 `/v1` 错误 `V1ErrorResponse`），并运行 `python -c "import yaml, api.schemas"` 验证导入正常
- [x] 1.2 新增 `api/openapi.py` 实现 `build_v1_openapi(app)` 与 `build_api_openapi(app)`，按 `/v1/*` 与 `/api/*` 分域过滤路由并注入对应安全方案（`ApiKeyAuth`/`BearerApiKeyAuth` 与 `SessionCookieAuth`/`SessionBearerAuth`）、`X-Request-Id` 响应头及错误模型，验证生成结果均为合法 OAS 3.1.0 结构且零跨界泄漏
- [x] 1.3 在 `main.py` 暴露 `GET /v1/openapi.json`（在 `V1GatewayMiddleware` 放行免 Key 读取且不写 `api_call_logs`）与 `GET /api/openapi.json`，新增 `scripts/export_openapi.py` 导出 `docs/openapi-v1.yaml` 与 `docs/openapi-api.yaml`，并新增 `tests/test_openapi_docs.py` 覆盖免鉴权读取、零路由遮蔽与防漂移校验

## 2. 对外 `/v1/*` API Key 服务接口 RESTful 对齐与类型化

- [x] 2.1 更新 `api/provider_v1.py`：将 `POST /v1/mailbox/accounts` 与 `POST /v1/sms/activations` 状态码改为 `201`，将 `POST /v1/sms/activations/{activation_id}/cancel` 改为 `DELETE /v1/sms/activations/{activation_id}`，将 `POST /v1/proxy/acquire` 改为 `POST /v1/proxies/leases`，将 `POST /v1/vision/answer` 改为 `POST /v1/vision/answers`，移除旧路由
- [x] 2.2 为 `api/provider_v1.py` 全部 12 个端点补齐强类型 Pydantic `response_model`、summary、tag 与 `responses` 错误声明（`400`/`401`/`403`/`404`/`413`/`501`/`502`/`503`/`504`），同步更新 `tests/test_provider_v1_api.py` 与 `tests/test_api_keys.py` 并运行 `pytest tests/test_provider_v1_api.py tests/test_api_keys.py -v` 全部通过
- [x] 2.3 运行 `python scripts/export_openapi.py` 生成首版 `docs/openapi-v1.yaml`，验证其中仅含 12 个 `/v1/*` 端点、无空响应 Schema 且 `tests/test_openapi_docs.py` 中 v1 校验通过

## 3. 认证、系统、健康与配置域 RESTful 整理

- [x] 3.1 重构 `api/auth.py` 将 `/api/auth/check`、`/api/auth/login`、`/api/auth/logout` 收敛为 `GET/POST/DELETE /api/auth/session`（登录开启密码时返回 `201`），更新 `AuthMiddleware` 公开路径白名单及强类型响应模型，同步更新 `tests/test_api_auth.py`、`tests/test_api_health.py` 与前端认证调用（`frontend/src/lib/utils.ts`、`frontend/src/App.tsx`、`frontend/test/auth.test.ts`）并验证全部通过
- [x] 3.2 重构 `api/system.py` 统一挂载至 `/api/system`（`GET /api/system/version`、`GET /api/system/solver`、`PATCH /api/system/solver`、`POST /api/system/solver/restarts`），并为 `api/health.py`、`api/config.py`、`api/stats.py` 补齐强类型 Pydantic 响应模型；同步更新 `tests/test_api_system.py`、`tests/test_api_stats.py` 及前端版本/Solver 调用并运行对应 pytest 与前端测试通过

## 4. 账号、平台动作与 OAuth 域 RESTful 整理

- [x] 4.1 重构 `api/accounts.py` 与 `api/account_checks.py`：将 20 个导出路由收敛为 `GET /api/accounts/exports` 与 `POST /api/accounts/exports`（统一 `format` 字段），将 12 个导入路由收敛为 `POST /api/accounts/imports`，将 `POST /api/accounts/delete` 改为 `DELETE /api/accounts` 与 `DELETE /api/accounts/{account_id}`，将 `POST /api/accounts/check` 改为 `POST /api/accounts/checks`（`202`），`POST /api/accounts` 返回 `201`，补齐全部响应模型并运行 `pytest tests/test_api_accounts.py tests/test_api_account_imports.py tests/test_api_account_checks.py -v` 通过
- [x] 4.2 重构 `api/actions.py`、`api/platforms.py` 与 `api/oauth.py`：调整为 `GET /api/platforms/{platform}/actions`、`GET /api/platforms/{platform}/capabilities`、`POST /api/accounts/{account_id}/actions/{action_id}`（`202`）与 `POST /api/platforms/grok/oauth-tasks`（`202`），补齐强类型响应模型；同步更新 `tests/test_api_platforms.py`、`tests/test_grok_oauth_api.py` 及前端账号/导出/导入/OAuth 组件并验证后端与 `npm test` 均通过

## 5. 任务、任务日志、代理与生命周期域 RESTful 整理

- [x] 5.1 重构 `api/tasks.py`、`api/task_commands.py`、`api/task_logs.py` 及 `main.py` 路由挂载：改为 `POST /api/tasks`（`201`）、`DELETE /api/tasks/{task_id}`、`DELETE /api/tasks`、`POST /api/tasks/{task_id}/cancellations`、`GET /api/tasks/{task_id}/events/stream`、`GET /api/task-logs`，补齐响应模型，同步更新前端任务历史与日志面板及对应后端/前端测试并验证通过
- [x] 5.2 重构 `api/proxies.py` 与 `api/lifecycle.py`：代理池调整为 `POST /api/proxies`（`201`）、`POST /api/proxies/batch`（`201`）、幂等 `PATCH /api/proxies/{proxy_id}`（显式 `is_active`）、`DELETE /api/proxies?status=invalid`、`POST /api/proxies/checks`（`202`）；生命周期调整为 `POST /api/lifecycle/{validity-checks|token-refreshes|trial-warnings}`；补齐响应模型，同步更新 `tests/test_api_proxies.py`、`tests/test_api_lifecycle.py` 及前端代理/高级设置页面并验证通过

## 6. Provider 管理、SMS 辅助、API Keys 与工作台域 RESTful 整理

- [x] 6.1 重构 `api/provider_definitions.py`、`api/provider_settings.py` 与 `api/sms.py`：补齐 `PUT /api/provider-definitions/{definition_id}` 与 `PUT /api/provider-settings/{definition_id}` 路径 ID，`POST` 返回 `201`，测试接口改为 `POST /api/provider-settings/tests`，将 Instant Mail 域名查询迁至 `GET /api/providers/mailbox/instant-mail/domains`，SMS 辅助查询归位至 `/api/providers/sms/{provider_key}/*`，补齐强类型响应模型并更新后端测试与前端设置页验证通过
- [x] 6.2 重构 `api/api_keys.py` 与 `api/provider_workbench.py`：`POST /api/api-keys` 返回 `201`，工作台对齐资源化路径（`POST /api/provider-workbench/mailbox/accounts` 返回 `201`、`POST /api/provider-workbench/sms/activations` 返回 `201`、`DELETE /api/provider-workbench/sms/activations`），补齐全部响应模型，同步更新 `tests/test_api_keys.py`、`tests/test_provider_workbench_api.py` 与前端 `ApiKeys`/`ApiLogs`/`ProviderWorkbench` 页面及 `frontend/test/provider-api.test.ts` 验证通过

## 7. 全量 OAS 导出与端到端集成验收

- [x] 7.1 运行 `python scripts/export_openapi.py` 重新生成最终版 `docs/openapi-v1.yaml` 与 `docs/openapi-api.yaml`，验证连续执行两次结果字节级一致且所有端点均含明确类型 Schema 与中文/英文描述
- [x] 7.2 执行前端全量检查（`cd frontend && npm run lint && npm test && npm run build`）及前端-OpenAPI 路径交叉校验，确认 `frontend/src/` 内不存在任何悬空或旧路径调用
- [x] 7.3 执行全量后端测试 `pytest`（包含 `tests/test_architecture_layers.py` 与 `tests/test_openapi_docs.py`），确认全量通过且无路由遮蔽、无文档漂移
- [x] 7.4 将全部 `/v1/*` 与 `/api/*` 路由 `summary`/`description`、Tag 说明、安全方案说明、响应头与核心 Pydantic 字段说明中文化，暴露 Swagger UI 页面 `GET /v1/docs`（免 Key、零审计）与 `GET /api/docs`（受会话认证保护），重新导出双份中文 OAS 3.1 YAML 并全量验证通过
