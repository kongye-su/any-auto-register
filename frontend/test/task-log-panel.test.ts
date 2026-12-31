import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import test from 'node:test'

const taskLogPanelSource = readFileSync(
  new URL('../src/components/tasks/TaskLogPanel.tsx', import.meta.url),
  'utf8',
)

test('log level filter avoids the native select text renderer', () => {
  assert.match(taskLogPanelSource, /<SelectPrimitive\.Trigger/)
  assert.doesNotMatch(taskLogPanelSource, /<select\b/)
})

test('task log panel pages historical events instead of loading all at once', () => {
  assert.match(taskLogPanelSource, /TASK_LOG_PAGE_SIZE/)
  assert.match(taskLogPanelSource, /buildTaskEventsPath/)
  assert.match(taskLogPanelSource, /loadOlder/)
  assert.match(taskLogPanelSource, /before:\s*0/)
  assert.doesNotMatch(taskLogPanelSource, /for \(let page = 0; page < 100/)
  assert.doesNotMatch(taskLogPanelSource, /limit=500/)
  assert.match(taskLogPanelSource, /events\/stream/)
})

