import assert from 'node:assert/strict'
import test from 'node:test'

import { apiDownload, apiFetch, checkAuthState } from '../src/lib/utils.ts'

test('API requests and downloads use same-origin cookies without Authorization', async t => {
  const fetch = t.mock.method(globalThis, 'fetch', async () => Response.json({ ok: true }))
  await apiFetch('/stats/overview')
  await apiDownload('/accounts/exports', { method: 'POST', body: '{}' })
  assert.equal(fetch.mock.callCount(), 2)
  for (const { arguments: [, opts] } of fetch.mock.calls) {
    assert.equal(opts?.credentials, 'same-origin')
    assert.equal(new Headers(opts?.headers).has('Authorization'), false)
  }
})

test('only protected 401s clear the legacy token, reload and reject as Unauthorized', async t => {
  const events: string[] = []
  Object.defineProperty(globalThis, 'window', {
    configurable: true,
    value: {
      localStorage: { removeItem: (key: string) => events.push(key) },
      location: { reload: () => events.push('reload') },
    },
  })
  t.after(() => { Reflect.deleteProperty(globalThis, 'window') })
  t.mock.method(globalThis, 'fetch', async () => new Response('Login failed', { status: 401 }))

  await assert.rejects(apiFetch('/auth/session'), { message: 'Login failed' })
  assert.deepEqual(events, [])
  for (const request of [apiFetch, apiDownload]) {
    await assert.rejects(request('/accounts'), { message: 'Unauthorized' })
    assert.deepEqual(events.splice(0), ['_auth_token', 'reload'])
  }
})

test('startup uses the server session and fails closed on invalid checks', async t => {
  const fetch = t.mock.method(globalThis, 'fetch', async () => { throw new Error('offline') })
  const open = { required: false, authenticated: true }
  for (const [response, state] of [
    [Response.json(open), 'open'],
    [Response.json({ required: true, authenticated: true }), 'authed'],
    [Response.json({ required: true, authenticated: false }), 'locked'],
    [Response.json(open, { status: 500 }), 'error'],
    [Response.json({ required: false }), 'error'],
    [Response.json({ required: 0, authenticated: true }), 'error'],
    [Response.json({ required: true, authenticated: 'false' }), 'error'],
    [new Response('invalid JSON'), 'error'],
  ] as const) {
    fetch.mock.mockImplementationOnce(async () => response)
    assert.equal(await checkAuthState(), state)
  }
  assert.equal(await checkAuthState(), 'error')
  const [url, opts] = fetch.mock.calls[0].arguments
  assert.equal(url, '/api/auth/session')
  assert.equal(opts?.credentials, 'same-origin')
})
