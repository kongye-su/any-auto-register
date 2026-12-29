# Design

## Context

详见 [proposal.md](./proposal.md)。该变更作为日后修订任务留档，独立于 `refactor-account-schema`，可在账号域重构完成后择机实施。前提是 SQLite 连接已启用 `PRAGMA foreign_keys=ON`。

## Goals / Non-Goals

**Goals:**
- 消除 `tasks`、`task_events`、`task_logs` 三张表中的明确冗余字段（`payload_json.platform`、`tasks.updated_at`、`task_logs.detail_json`）。
- 补齐 `task_events.task_id` 物理外键级联删除和 `task_logs` 统计索引。

**Non-Goals:**
- 不改变 `tasks` 的 8 态状态机、SSE 推送协议、以及 `result_json`（`errors` / `cashier_urls` / `data`）和 `tasks.error` 的职责分工。
- 不改变 `tasks` 队列调度策略（平台限流、账号互斥）。

## Decisions

### Decision 1：`tasks` 去重与字段精简
- `create_register_task`、`create_account_check_task`、`create_platform_action_task`、`create_oauth_task` 写入 `payload_json` 前剔除 `"platform"`；`execute_task` 改为把 `task.platform` 显式传给各类型 handler（不再依赖 `payload.get("platform")`）。
- 从 `TaskModel` 及 `serialize_task` 中移除全仓零读取的 `updated_at`。

### Decision 2：`task_events` 补齐物理外键与级联删除
- `TaskEventModel.task_id` 声明 `foreign_key="tasks.id"` 与 `ON DELETE CASCADE`（配合引擎级 `PRAGMA foreign_keys=ON`），简化 `delete_tasks` 中的手工删事件循环。

### Decision 3：`task_logs` 裁剪空列并补充统计索引
- 从 `TaskLog`、`TaskLogRecord`、`TaskLogsRepository` 和 `_save_task_log` 中移除恒为空的 `detail_json`。
- 为 `TaskLog.platform`、`TaskLog.status`、`TaskLog.created_at` 增加索引，支撑 `/stats/overview`、`/stats/by-platform`、`/stats/by-day`、`/stats/errors`。

## Open Questions

- 实施时可再确认是否顺手将 `task_logs` 重命名为更贴合语义的 `registration_logs`（涉及 `api/task_logs.py` 及相关命名）。
