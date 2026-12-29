# Design

## Context

详见 [proposal.md](./proposal.md)。全仓静态检索确认 `local_ms_pool` 仅涉及 5 个后端文件，无前端硬编码引用，无现有测试或文档引用，可作为独立、零向后兼容的清理变更一次性移除。

## Goals / Non-Goals

**Goals:**
- 彻底删除本地微软邮箱池驱动、工厂入口、内置定义与平台提示引用。
- 避免残留失效的 `driver_type = "local_ms_pool"` 定义在前端 `custom` 分组继续显示。

**Non-Goals:**
- 不改动 `outlook_email_api` 或其他邮箱 Provider。
- 不为旧 `local_ms_pool` 配置提供自动迁移脚本（遵循仓库无向后兼容原则）。

## Decisions

### Decision 1：直接删除模块与注册，不保留任何别名或回退
- 删除 `core/local_ms_mailbox.py` 与 `providers/mailbox/local_ms_pool.py`。
- 删除 `core/base_mailbox.py` 中的 `_create_local_ms_pool` 及其在 `MAILBOX_FACTORY_REGISTRY` 里的 `local_ms_pool` / `local_ms` 键。
- 从 `infrastructure/provider_definitions_repository.py` 的 `_BUILTIN_DEFINITIONS` 删除 `local_ms_pool` 条目；同时在 `core/db.py` 现有清理步骤中（或重建空库时）确保旧本地库若残留该定义与配置也不会干扰展示。
- 更新 `platforms/github/plugin.py` 预检条件，仅保留 `outlook_email_api`。

## Risks / Trade-offs

- **本地已有 `account_manager.db` 残留旧 `local_ms_pool` 记录** → 在任务中包含验证/清理说明，避免旧库启动后设置页仍残留已删除驱动的卡片。
