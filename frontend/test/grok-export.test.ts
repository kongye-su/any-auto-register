import assert from 'node:assert/strict'
import test from 'node:test'

import {
  buildGrokExportRequest,
  GROK_EXPORT_MODES,
} from '../src/lib/grok-export.ts'

const filters = {
  lifecycleStatus: 'trial',
  validityStatus: 'valid',
  plan: 'supergrok',
  search: 'selected@example.com',
}

test('Grok export dialog exposes every supported export mode', () => {
  assert.deepEqual(GROK_EXPORT_MODES.map((mode) => mode.value), [
    'grok',
    'any2api',
    'grok-sso',
    'grok-cpa',
  ])
})

test('explicit account selection ignores list filters', () => {
  assert.deepEqual(buildGrokExportRequest([8, 3], filters), {
    platform: 'grok',
    ids: [8, 3],
    select_all: false,
    lifecycle_status_filter: null,
    validity_status_filter: null,
    plan_filter: null,
    search_filter: null,
  })
})

test('empty selection exports the current filtered Grok result', () => {
  assert.deepEqual(buildGrokExportRequest([], filters), {
    platform: 'grok',
    ids: [],
    select_all: true,
    lifecycle_status_filter: 'trial',
    validity_status_filter: 'valid',
    plan_filter: 'supergrok',
    search_filter: 'selected@example.com',
  })
})

test('blank filters serialize as null for select-all export', () => {
  assert.deepEqual(buildGrokExportRequest([], {
    lifecycleStatus: '',
    validityStatus: '',
    plan: '',
    search: '',
  }), {
    platform: 'grok',
    ids: [],
    select_all: true,
    lifecycle_status_filter: null,
    validity_status_filter: null,
    plan_filter: null,
    search_filter: null,
  })
})
