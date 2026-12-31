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

### Decision 1：直接删除模块与注册，不保留任何别名、特判或回退
- 删除 `providers/mailbox/local_ms_pool.py`（自动发现机制将不再注册 `local_ms_pool`）。
- 从 `db/provider_definitions_repository.py` 的 `_BUILTIN_DEFINITIONS` 删除 `local_ms_pool` 条目。
- 更新 `platforms/github/plugin.py` 预检条件，仅保留 `outlook_email_api`。
- 不在任何生产代码中保留对 `local_ms_pool` 或 `local_ms` 的特判或专门报错逻辑。

## Risks / Trade-offs

- **本地已有 `account_manager.db` 残留旧 `local_ms_pool` 记录** → 在任务中包含验证/清理说明，避免旧库启动后设置页仍残留已删除驱动的卡片。
