# Proposal

## Why

当前任务域三张表（`tasks`、`task_events`、`task_logs`）存在若干结构冗余与约束缺失：`tasks.payload_json` 与顶层列 `tasks.platform` 重复存平台名、`tasks.updated_at` 全仓零读取、`task_events.task_id` 缺少物理外键级联删除、以及仅用于注册成功率统计的 `task_logs` 带有永远为空的 `detail_json` 且缺失统计查询索引。先独立留档为后续修订任务，不阻塞当前账号域重构。

## What Changes

- **BREAKING** 清理 `tasks` 表与读写层：
  - 移除 `tasks.payload_json` 中重复的 `"platform"` 键，任务调度与执行统一读取 `tasks.platform`。
  - 删除全仓零读取的 `tasks.updated_at` 列（保留 `created_at`、`started_at`、`finished_at`）。
- **BREAKING** 为 `task_events.task_id` 补齐指向 `tasks.id` 的物理外键与 `ON DELETE CASCADE` 级联删除，移除手工循环删事件代码。
- **BREAKING** 精简 `task_logs`（单次注册结果统计明细表）：
  - 删除永远写入 `"{}"` 且零读取的 `detail_json` 列。
  - 为统计查询高频列 `platform`、`status`、`created_at` 补齐索引。

## Capabilities

### New Capabilities

- `task-storage`: 规范持久化任务队列、任务事件流与注册统计日志三张表的结构约束、外键级联与索引要求。

### Modified Capabilities

<!-- 项目当前尚无既有 openspec/specs/ 基线。 -->

## Impact

- 数据库模型：`core/db.py`（`TaskModel`、`TaskEventModel`、`TaskLog`）
- 任务编排与查询：`application/tasks.py`、`application/task_commands.py`、`infrastructure/task_logs_repository.py`、`domain/task_logs.py`
- 统计接口：`api/stats.py`、`api/task_logs.py`
