# Proposal

## Why

内置的「本地微软邮箱池」（`local_ms_pool`）目前被归类在前端设置页的 `custom` 分组中，与其他自定义邮箱驱动职责混淆，且当前架构不再需要维护基于本地心蓝文本文件的微软邮箱池逻辑。遵循无向后兼容的发版前清理原则，直接将其从代码与配置定义中彻底移除。

## What Changes

- **BREAKING** 删除 `local_ms_pool` 邮箱 Provider 实现文件 `core/local_ms_mailbox.py` 与驱动注册文件 `providers/mailbox/local_ms_pool.py`。
- **BREAKING** 从 `core/base_mailbox.py` 的邮箱工厂映射中移除 `local_ms_pool` / `local_ms` 创建入口。
- **BREAKING** 从 `infrastructure/provider_definitions_repository.py` 的 `_BUILTIN_DEFINITIONS` 中移除 `local_ms_pool` 内置定义。
- 清理 `platforms/github/plugin.py` 预检日志中对 `local_ms_pool` 的引用（仅保留 `outlook_email_api` 提示）。
- 若本地数据库中存在旧的 `local_ms_pool` 定义或配置记录，在启动清理或文档中明确不予保留。

## Capabilities

### New Capabilities

- `mailbox-providers`: 规范内置邮箱 Provider 目录与工厂解析行为，明确不再提供 `local_ms_pool` 本地微软邮箱池。

### Modified Capabilities

<!-- 项目当前尚无既有 openspec/specs/ 基线。 -->

## Impact

- 删除文件：`core/local_ms_mailbox.py`、`providers/mailbox/local_ms_pool.py`
- 修改文件：`core/base_mailbox.py`、`infrastructure/provider_definitions_repository.py`、`platforms/github/plugin.py`
- 不涉及前端代码改动（前端设置页由后端 `/config/options` 动态渲染 Provider 列表）
