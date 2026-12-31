import assert from 'node:assert/strict'
import test from 'node:test'

import {
  KEY_SCOPES, buildKeyPayload, buildQuery, keyStatus, logQueries, logsPath, pageBounds,
  parseIpWhitelist, providerError, toggleScope, workbenchPath, type KeyForm,
} from '../src/lib/provider-api.ts'

const form: KeyForm = {
  name: '  worker  ', scopes: ['mailbox', 'sms'], whitelist: '127.0.0.1, ::1', expiration: 'never', customDate: '',
}
const fields = { name: 'worker', scopes: ['mailbox', 'sms'], ip_whitelist: ['127.0.0.1', '::1'] }

test('key filters omit blank values and encode names and wildcard scopes', () => {
  assert.equal(buildQuery({ search: ' ', scope: null, status: undefined }), '')
  assert.equal(buildQuery({ search: ' a+b & c ', status: 'disabled', scope: '*' }), '?search=a%2Bb+%26+c&status=disabled&scope=*')
  assert.equal(buildQuery({ before_days: 30 }), '?before_days=30')
})

test('log and workbench links preserve opaque IDs and select the target filter', () => {
  assert.equal(logsPath({ api_key_id: 7 }), '/logs?api_key_id=7')
  const session_id = 'sms_a+b/c?d=#5'
  assert.equal(logsPath({ session_id }), '/logs?session_id=sms_a%2Bb%2Fc%3Fd%3D%235')
  assert.equal(workbenchPath(session_id), '/workbench?session_id=sms_a%2Bb%2Fc%3Fd%3D%235')
})

test('call filters scope stats by key and days only, with session links taking precedence', () => {
  const query = logQueries(new URLSearchParams({
    tab: 'sessions', session_id: 's+1', request_id: 'r', status_group: '4xx', status_code: '403',
    api_key_id: '9', days: '7', provider_type: 'sms', status: 'failed', page: '2',
  }))
  assert.equal(query.sessions, false)
  assert.equal(query.stats, '/provider-api/stats?api_key_id=9&days=7')
  assert.equal(query.list, '/provider-api/logs?api_key_id=9&provider_type=sms&page=2&page_size=30&days=7&status_group=4xx&status_code=403&request_id=r&session_id=s%2B1')
})

test('session filters discard call-only fields and reject invalid page numbers', () => {
  const query = logQueries(new URLSearchParams('tab=sessions&api_key_id=3&provider_type=mailbox&status=active&status_group=2xx&page=-2&request_id=q'))
  assert.equal(query.sessions, true)
  assert.equal(query.list, '/provider-api/sessions?api_key_id=3&provider_type=mailbox&page=1&page_size=30&status=active')
  assert.equal(logQueries(new URLSearchParams()).list, '/provider-api/logs?page=1&page_size=30&days=30')
})

test('whitelist handles mixed separators and leaves IPv4, IPv6 and CIDR entries intact', () => {
  assert.deepEqual(parseIpWhitelist(' 10.0.0.0/8, 127.0.0.1\r\n\n::1，2001:db8::/32, '), ['10.0.0.0/8', '127.0.0.1', '::1', '2001:db8::/32'])
  assert.deepEqual(parseIpWhitelist(' ,\n'), [])
})

test('wildcard and individual scopes replace each other and can be deselected', () => {
  assert.deepEqual(toggleScope(['sms', 'vision'], '*'), ['*'])
  assert.deepEqual(toggleScope(['*'], 'proxy'), ['proxy'])
  assert.deepEqual(toggleScope(['sms'], 'captcha'), ['sms', 'captcha'])
  assert.deepEqual(toggleScope(['*'], '*'), [])
  assert.deepEqual(toggleScope(['sms', 'captcha'], 'sms'), ['captcha'])
  assert.deepEqual(buildKeyPayload({ ...form, scopes: [...KEY_SCOPES] }).scopes, ['*'])
})

test('create and edit send exactly one expiration method and allow clearing restrictions', () => {
  const original = { expires_at: '2026-01-01T00:00:00Z' }
  assert.deepEqual(buildKeyPayload(form), { ...fields, expires_at: null })
  assert.deepEqual(buildKeyPayload({ ...form, whitelist: '' }, original), { ...fields, ip_whitelist: [], expires_at: null })
  for (const expiration of [7, 30, 90]) {
    assert.deepEqual(buildKeyPayload({ ...form, expiration, customDate: '2027-03-01T12:30' }, original), { ...fields, expires_in_days: expiration })
  }
  const custom = { ...form, expiration: 'custom' as const, customDate: '2027-03-01T12:30:01' }
  assert.deepEqual(buildKeyPayload(custom), { ...fields, expires_at: new Date(2027, 2, 1, 12, 30, 1).toISOString() })
  assert.deepEqual(buildKeyPayload(custom, { expires_at: new Date(2027, 2, 1, 12, 30, 1, 456).toISOString() }), fields)
})

test('invalid names, scopes and expiration cannot be submitted', () => {
  assert.throws(() => buildKeyPayload({ ...form, name: ' ' }), /名称/)
  for (const scopes of [[], ['mail'], ['*', 'other']]) assert.throws(() => buildKeyPayload({ ...form, scopes }), /权限/)
  for (const expiration of [0, -2, 1.25, NaN, Infinity]) assert.throws(() => buildKeyPayload({ ...form, expiration }), /正整数/)
  assert.throws(() => buildKeyPayload({ ...form, expiration: 'custom' }), /过期时间/)
})

test('expiration takes effect at the exact deadline independently of the enable switch', () => {
  const expires_at = '2026-12-31T07:00:00Z'
  const now = Date.parse(expires_at)
  assert.equal(keyStatus({ enabled: true, expires_at: null }, now), 'active')
  assert.equal(keyStatus({ enabled: true, expires_at }, now - 1), 'active')
  assert.equal(keyStatus({ enabled: false, expires_at }, now - 1), 'disabled')
  assert.equal(keyStatus({ enabled: true, expires_at }, now), 'expired')
  assert.equal(keyStatus({ enabled: false, expires_at }, now + 1), 'expired')
})

test('pagination clamps empty, first and shortened last pages after cleanup', () => {
  assert.deepEqual(pageBounds(2, 0, 30), { current: 1, count: 1, start: 0, end: 0 })
  assert.deepEqual(pageBounds(-1, 60, 30), { current: 1, count: 2, start: 1, end: 30 })
  assert.deepEqual(pageBounds(7, 32, 30), { current: 2, count: 2, start: 31, end: 32 })
})

test('API failures expose plain text, FastAPI details and validation messages', () => {
  assert.equal(providerError(new Error('network error')), 'network error')
  assert.equal(providerError(new Error('{"detail":"invalid CIDR"}')), 'invalid CIDR')
  assert.equal(providerError(new Error('{"detail":[{"msg":"first"},{"msg":"second"}]}')), 'first、second')
  assert.equal(providerError(new Error('{"message":"failed"}')), 'failed')
})
