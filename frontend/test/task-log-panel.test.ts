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
