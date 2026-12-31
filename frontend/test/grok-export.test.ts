import assert from 'node:assert/strict'
import test from 'node:test'

import {
  buildGrokExportRequest,
  GROK_EXPORT_MODES,
} from '../src/lib/grok-export.ts'

const filters = {
  accountType: 'with_credentials',
  accountStatus: 'unchecked',
  subscriptionStatus: 'trial',
  subscriptionPlan: 'supergrok',
  credentialStatus: 'valid',
  oauthStatus: 'expired',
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
  assert.deepEqual(buildGrokExportRequest('grok-sso', [8, 3], filters), {
    platform: 'grok',
    format: 'grok-sso',
    ids: [8, 3],
    select_all: false,
    account_type: null, account_status: null, subscription_status: null,
    subscription_plan: null, credential_status: null, oauth_status: null,
    search_filter: null,
  })
})

test('empty selection exports the current filtered Grok result', () => {
  assert.deepEqual(buildGrokExportRequest('any2api', [], filters), {
    platform: 'grok',
    format: 'any2api',
    ids: [],
    select_all: true,
    account_type: 'with_credentials', account_status: 'unchecked', subscription_status: 'trial',
    subscription_plan: 'supergrok', credential_status: 'valid', oauth_status: 'expired',
    search_filter: 'selected@example.com',
  })
})

test('blank filters serialize as null for select-all export', () => {
  assert.deepEqual(buildGrokExportRequest('grok-cpa', [], {
    accountType: '', accountStatus: '', subscriptionStatus: '', subscriptionPlan: '',
    credentialStatus: '', oauthStatus: '',
    search: '',
  }), {
    platform: 'grok',
    format: 'grok-cpa',
    ids: [],
    select_all: true,
    account_type: null, account_status: null, subscription_status: null,
    subscription_plan: null, credential_status: null, oauth_status: null,
    search_filter: null,
  })
})
