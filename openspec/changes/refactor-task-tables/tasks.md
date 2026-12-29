# Tasks

## 1. Clean Up `tasks` Schema and Payload Duplication

- [ ] 1.1 Remove `updated_at` from `TaskModel` in `core/db.py` and from task mutation/serialization helpers in `application/tasks.py`, and verify task creation/status update tests pass
- [ ] 1.2 Stop storing `"platform"` inside `tasks.payload_json` in `create_register_task`, `create_account_check_task`, `create_platform_action_task`, and `create_oauth_task`, pass `task.platform` directly to task handlers in `execute_task`, and verify all task execution tests pass

## 2. Enforce Foreign Key Cascade on `task_events`

- [ ] 2.1 Add a physical foreign key with `ON DELETE CASCADE` from `TaskEventModel.task_id` to `tasks.id` in `core/db.py` (ensuring SQLite `PRAGMA foreign_keys=ON` is active), simplify manual event deletion in `application/tasks.py:delete_tasks`, and verify deleting a task cascades its events in tests

## 3. Simplify and Index `task_logs`

- [ ] 3.1 Remove `detail_json` from `TaskLog`, `TaskLogRecord`, `TaskLogsRepository`, and `_save_task_log`, add indexes on `TaskLog.platform`, `TaskLog.status`, and `TaskLog.created_at` in `core/db.py`, and verify `/stats/*` and `/tasks/logs` tests pass
- [ ] 3.2 Run `pytest` across the full test suite and confirm no regressions in task scheduling, SSE streaming, or registration statistics
