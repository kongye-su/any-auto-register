import assert from 'node:assert/strict'
import test from 'node:test'

import {
  TASK_LOG_PAGE_SIZE,
  buildTaskEventsPath,
  isNearBottom,
  mergeTaskLogEvents,
  shouldLoadOlderLogs,
} from '../src/lib/task-log-events.ts'

test('task log page size defaults to 50', () => {
  assert.equal(TASK_LOG_PAGE_SIZE, 50)
})

test('buildTaskEventsPath supports latest page and older-page queries', () => {
  assert.equal(
    buildTaskEventsPath({ taskId: 'task_1', before: 0, limit: 50 }),
    '/tasks/task_1/events?before=0&limit=50',
  )
  assert.equal(
    buildTaskEventsPath({ taskId: 'task_1', before: 120, limit: 50 }),
    '/tasks/task_1/events?before=120&limit=50',
  )
  assert.equal(
    buildTaskEventsPath({ taskId: 'task_1', since: 200, limit: 50 }),
    '/tasks/task_1/events?since=200&limit=50',
  )
})

test('mergeTaskLogEvents keeps ascending unique ids', () => {
  const merged = mergeTaskLogEvents(
    [{ id: 2 }, { id: 4 }],
    [{ id: 1 }, { id: 2 }, { id: 3 }],
  )
  assert.deepEqual(merged.map(item => item.id), [1, 2, 3, 4])
})

test('older logs load only when scrolled near the top', () => {
  assert.equal(shouldLoadOlderLogs({ scrollTop: 0, loadingOlder: false, hasOlder: true }), true)
  assert.equal(shouldLoadOlderLogs({ scrollTop: 80, loadingOlder: false, hasOlder: true }), false)
  assert.equal(shouldLoadOlderLogs({ scrollTop: 0, loadingOlder: true, hasOlder: true }), false)
  assert.equal(shouldLoadOlderLogs({ scrollTop: 0, loadingOlder: false, hasOlder: false }), false)
})

test('near-bottom helper keeps live auto-scroll sticky', () => {
  assert.equal(isNearBottom({ scrollTop: 900, clientHeight: 100, scrollHeight: 1000 }), true)
  assert.equal(isNearBottom({ scrollTop: 100, clientHeight: 100, scrollHeight: 1000 }), false)
})
