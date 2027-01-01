from http import HTTPStatus

from fastapi import FastAPI, routing
from fastapi.openapi.utils import get_openapi

from api.schemas import V1ErrorResponse

# FastAPI versions with lazy router inclusion expose prefixed paths via route contexts.
iter_routes = getattr(routing, "iter_route_contexts", iter)

_PUBLIC_OPERATIONS = {
    ("/api/health", "get"),
    ("/api/ready", "get"),
    ("/api/auth/session", "get"),
    ("/api/auth/session", "post"),
    ("/api/auth/session", "delete"),
}

_V1_STATUS_DESCRIPTIONS = {
    400: "请求参数无效或格式错误",
    401: "缺少 API Key、密钥无效、已禁用或已过期",
    403: "API Key 缺少所需 Scope 或客户端 IP 不在白名单内",
    404: "目标资源或会话句柄不存在/已过期",
    413: "请求体超过 10 MiB 大小限制",
    500: "服务器内部错误",
    501: "当前所选 Provider 驱动不支持该能力",
    502: "上游 Provider 返回异常",
    503: "无可用的已启用 Provider 或静态代理",
    504: "等待上游验证码、链接或识别结果超时",
}

_V1_TAGS = [
    {"name": "Providers", "description": "查询当前 API Key 授权范围内可用的 Provider 列表"},
    {"name": "Mailbox", "description": "临时邮箱分配与验证码/验证链接轮询服务"},
    {"name": "SMS", "description": "接码号码租用、短信验证码获取、完成确认与取消释放"},
    {"name": "Captcha", "description": "Turnstile 与图片验证码识别服务"},
    {"name": "Proxy", "description": "动态代理与代理池租约获取服务"},
    {"name": "Vision", "description": "多图视觉问答服务"},
]

_API_TAGS = [
    {"name": "auth", "description": "管理端密码会话登录、状态检查与登出"},
    {"name": "health", "description": "服务存活与就绪探针"},
    {"name": "system", "description": "应用版本信息与内置验证码 Solver 控制"},
    {"name": "config", "description": "全局应用配置读写与可选项元数据"},
    {"name": "stats", "description": "注册成功率、按平台/按天/按代理统计与错误分布"},
    {"name": "accounts", "description": "账号增删改查、批量导入导出与统计"},
    {"name": "account-checks", "description": "异步账号有效性检测任务"},
    {"name": "platforms", "description": "已注册平台列表与能力元数据"},
    {"name": "actions", "description": "平台扩展动作目录与账号动作触发"},
    {"name": "oauth", "description": "平台 OAuth 授权与令牌刷新任务"},
    {"name": "tasks", "description": "后台任务列表、详情与分页事件日志查询"},
    {"name": "task-commands", "description": "创建注册任务、取消、删除与 SSE 实时事件流"},
    {"name": "task-logs", "description": "历史注册任务日志分页查询"},
    {"name": "proxies", "description": "静态代理池增删改查、启停与连通性检测"},
    {"name": "lifecycle", "description": "账号生命周期策略配置与手动触发"},
    {"name": "provider-definitions", "description": "Provider 定义模板与驱动元数据管理"},
    {"name": "provider-settings", "description": "Provider 实例配置、连通性测试与 Instant Mail 域名查询"},
    {"name": "sms", "description": "SMS 供应商国家、服务、余额与价格辅助查询"},
    {"name": "api-keys", "description": "对外 /v1 API Key 密钥管理"},
    {"name": "provider-api-audit", "description": "对外 /v1 调用统计、审计日志与服务会话查询"},
    {"name": "provider-workbench", "description": "管理端免 Key 的邮箱与接码服务调试工作台"},
]


def _domain_openapi(app: FastAPI, prefix: str, *, title: str, description: str, tags: list[dict[str, str]]) -> dict:
    excluded = {"/v1/openapi.json", "/v1/docs", "/api/openapi.json", "/api/docs"}
    routes = [
        route
        for route in iter_routes(app.routes)
        if route.path and route.path.startswith(prefix) and route.path not in excluded
    ]
    return get_openapi(
        title=title,
        version=app.version,
        description=description,
        openapi_version="3.1.0",
        routes=routes,
        tags=tags,
    )


def _provider_errors(path: str, scope: str) -> tuple[int, ...]:
    if scope == "providers":
        return ()
    if scope == "proxy":
        return (503,)
    if scope in {"captcha", "vision"}:
        return (501, 502, 503, 504)
    if "{mailbox_id}" in path:
        return (404, 501, 502, 504)
    if "{activation_id}" in path:
        return (404, 502, 504) if path.endswith("/wait-code") else (404, 502)
    return (502, 503)


def build_v1_openapi(app: FastAPI) -> dict:
    spec = _domain_openapi(
        app,
        "/v1/",
        title=f"{app.title} 外部服务 API (v1)",
        description=(
            "面向外部集成方的 API Key Provider 服务接口，覆盖临时邮箱、接码、验证码、代理与视觉问答能力。\n\n"
            "- 鉴权方式：请求头 `X-API-Key: <key>` 或 `Authorization: Bearer <key>`（禁止通过 URL Query 传递密钥）。\n"
            "- 追踪标识：所有响应均返回 `X-Request-Id` 响应头。\n"
            "- 错误格式：所有 4xx/5xx 响应均遵循统一的 `V1ErrorResponse` 结构。"
        ),
        tags=_V1_TAGS,
    )
    components = spec.setdefault("components", {})
    components["securitySchemes"] = {
        "ApiKeyAuth": {
            "type": "apiKey",
            "in": "header",
            "name": "X-API-Key",
            "description": "通过请求头 X-API-Key 传递在管理端创建的外部服务 API Key",
        },
        "BearerApiKeyAuth": {
            "type": "http",
            "scheme": "bearer",
            "description": "通过请求头 Authorization: Bearer <API Key> 传递外部服务 API Key",
        },
    }
    schemas = components.setdefault("schemas", {})
    schemas["V1ErrorResponse"] = V1ErrorResponse.model_json_schema()
    # The v1 validation handler returns 400 in the gateway's error format.
    schemas.pop("HTTPValidationError", None)
    schemas.pop("ValidationError", None)
    for path, operations in spec["paths"].items():
        domain = path.split("/", 3)[2]
        scope = "proxy" if domain == "proxies" else domain
        scope_note = (
            "权限范围（Scope）：按当前 API Key 拥有的 Scope 自动过滤返回结果。"
            if scope == "providers"
            else f"权限范围（Scope）：需要 `{scope}`（或通配符 `*`）。"
        )
        for operation in operations.values():
            operation["security"] = [{"ApiKeyAuth": []}, {"BearerApiKeyAuth": []}]
            description = operation.get("description", "")
            if "scope" not in description.lower():
                operation["description"] = f"{description}\n\n{scope_note}".strip()
            responses = operation["responses"]
            responses.pop("422", None)
            for status in (400, 401, 403, 413, 500, *_provider_errors(path, scope)):
                status_key = str(status)
                desc = _V1_STATUS_DESCRIPTIONS.get(status, HTTPStatus(status).phrase)
                entry = responses.setdefault(status_key, {"description": desc})
                if entry.get("description") in {None, "", HTTPStatus(status).phrase, "Successful Response"}:
                    entry["description"] = desc
            for status, response in responses.items():
                if status.startswith("2") and response.get("description") == "Successful Response":
                    response["description"] = "请求成功"
                response.setdefault("headers", {})["X-Request-Id"] = {
                    "description": "本次请求的唯一追踪 ID",
                    "schema": {"type": "string"},
                }
                if status.startswith(("4", "5")):
                    media = response.setdefault("content", {}).setdefault("application/json", {})
                    media["schema"] = {"$ref": "#/components/schemas/V1ErrorResponse"}
    return spec


def build_api_openapi(app: FastAPI) -> dict:
    spec = _domain_openapi(
        app,
        "/api/",
        title=f"{app.title} 管理端 API",
        description=(
            "面向 Web 控制台与项目维护者的内部管理接口文档。\n\n"
            "- 鉴权方式：开启 `APP_PASSWORD` 时，通过 `POST /api/auth/session` 获取 `_auth` HttpOnly Cookie 或 Bearer 会话令牌。\n"
            "- 公开端点：`GET /api/health`、`GET /api/ready` 以及 `GET/POST/DELETE /api/auth/session` 无需登录即可访问。"
        ),
        tags=_API_TAGS,
    )
    spec.setdefault("components", {})["securitySchemes"] = {
        "SessionCookieAuth": {
            "type": "apiKey",
            "in": "cookie",
            "name": "_auth",
            "description": "登录 POST /api/auth/session 后由服务端下发的 HttpOnly 会话 Cookie",
        },
        "SessionBearerAuth": {
            "type": "http",
            "scheme": "bearer",
            "description": "通过 Authorization: Bearer <session_token> 传递登录返回的派生会话令牌（非明文密码）",
        },
    }
    for path, operations in spec["paths"].items():
        for method, operation in operations.items():
            if (path, method) in _PUBLIC_OPERATIONS:
                operation["security"] = []
            else:
                operation["security"] = [{"SessionCookieAuth": []}, {"SessionBearerAuth": []}]
            for status, response in operation.get("responses", {}).items():
                if status.startswith("2") and response.get("description") == "Successful Response":
                    response["description"] = "请求成功"
                elif status == "422" and response.get("description") == "Validation Error":
                    response["description"] = "请求参数校验失败"
    return spec
