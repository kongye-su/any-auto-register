# Proposal

## Why

内置的「本地微软邮箱池」（`local_ms_pool`）目前被归类在前端设置页的 `custom` 分组中，与其他自定义邮箱驱动职责混淆，且当前架构不再需要维护基于本地心蓝文本文件的微软邮箱池逻辑。遵循无向后兼容的发版前清理原则，直接将其从代码与配置定义中彻底移除。

## What Changes

- **BREAKING** 删除 `local_ms_pool` 邮箱 Provider 实现文件 `providers/mailbox/local_ms_pool.py`（移除注册与全部实现，不保留任何别名或特判逻辑）。
- **BREAKING** 从 `db/provider_definitions_repository.py` 的 `_BUILTIN_DEFINITIONS` 中移除 `local_ms_pool` 内置定义。
- 清理 `platforms/github/plugin.py` 预检日志中对 `local_ms_pool` 的引用（仅保留 `outlook_email_api` 提示）。
- 遵循无向后兼容原则，不保留旧定义/配置的迁移或专门报错逻辑。

## Capabilities

### New Capabilities

- `mailbox-providers`: 规范内置邮箱 Provider 目录与平台预检行为，明确不再提供 `local_ms_pool` 本地微软邮箱池。

### Modified Capabilities

<!-- 项目当前尚无既有 mailbox-providers 基线。 -->

## Impact

- 删除文件：`providers/mailbox/local_ms_pool.py`
- 修改文件：`db/provider_definitions_repository.py`、`platforms/github/plugin.py`
- 不涉及前端代码改动（前端设置页由后端 `/api/config/options` 动态渲染 Provider 列表）
