import assert from 'node:assert/strict'
import test from 'node:test'

import {
  buildGrokOAuthRequest,
  clampGrokOAuthConcurrency,
  GROK_OAUTH_TASKS_PATH,
} from '../src/lib/grok-oauth.ts'

test('Grok OAuth submits to the platform task resource', () => {
  assert.equal(GROK_OAUTH_TASKS_PATH, '/platforms/grok/oauth-tasks')
})

test('OAuth concurrency stays within the backend worker limit', () => {
  assert.equal(clampGrokOAuthConcurrency(0), 1)
  assert.equal(clampGrokOAuthConcurrency(3), 3)
  assert.equal(clampGrokOAuthConcurrency(9), 5)
  assert.equal(clampGrokOAuthConcurrency(Number.NaN), 1)
})

test('OAuth request serializes selected mode, proxy choice, and concurrency', () => {
  assert.deepEqual(buildGrokOAuthRequest([9, 3], {
    mode: 'refresh',
    concurrency: 9,
    useProxy: true,
  }), {
    ids: [9, 3],
    mode: 'refresh',
    concurrency: 5,
    use_proxy: true,
  })
})

test('empty IDs keep the backend all-account selection behavior', () => {
  assert.deepEqual(buildGrokOAuthRequest([], {
    mode: 'authorize',
    concurrency: 1,
    useProxy: false,
  }), {
    ids: [],
    mode: 'authorize',
    concurrency: 1,
    use_proxy: false,
  })
})
