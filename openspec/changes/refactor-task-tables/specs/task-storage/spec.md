# Spec Delta

## Purpose

Defines the cleaned-up persistence contracts for background task records, task event streams, and registration statistics logs without redundant fields or missing foreign-key and index constraints.

## ADDED Requirements

### Requirement: Task platform is stored solely on the tasks table column
The system SHALL store the target platform in `tasks.platform` and SHALL NOT duplicate `"platform"` inside `tasks.payload_json` when creating or executing tasks.

#### Scenario: Creating and executing a task
- **WHEN** a register, account check, platform action, or OAuth task is created
- **THEN** `tasks.platform` stores the normalized platform name, `tasks.payload_json` omits `"platform"`, and task execution reads the platform from the task record column

### Requirement: Task events cascade on task deletion
The `task_events` table SHALL enforce a foreign key from `task_events.task_id` to `tasks.id` with `ON DELETE CASCADE`.

#### Scenario: Deleting a task removes its events
- **WHEN** a row in `tasks` is deleted
- **THEN** all `task_events` rows referencing that `task_id` are automatically deleted by the database without orphaned event rows remaining

### Requirement: Registration statistics log table excludes unused detail payload and indexes query columns
The `task_logs` table SHALL NOT include the unused `detail_json` column and SHALL provide indexes on `platform`, `status`, and `created_at` to support statistics queries.

#### Scenario: Recording and querying registration attempts
- **WHEN** a registration attempt succeeds or fails and `/stats/*` endpoints aggregate results by platform, status, and time window
- **THEN** the log row persists without `detail_json` and statistics queries return accurate counts using indexed columns
