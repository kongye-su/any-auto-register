import assert from 'node:assert/strict'
import test from 'node:test'

import {
  KEY_SCOPES, buildKeyPayload, buildQuery, buildWorkbenchPayload, keyStatus, logQueries, logsPath, pageBounds,
  parseIpWhitelist, parseWorkbenchExtra, providerError, toggleScope, workbenchDomain, workbenchPath, workbenchRequest, type KeyForm,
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

function inputs(values: Record<string, string>) {
  const data = new FormData()
  for (const [name, value] of Object.entries(values)) data.set(name, value)
  return data
}

test('workbench opens the domain of a linked session and defaults to mailbox', () => {
  assert.equal(workbenchDomain(' sms_a+b/c '), 'sms')
  for (const id of ['mbx_123', 'unknown', '', null]) assert.equal(workbenchDomain(id), 'mailbox')
})

test('workbench uses resource methods for create and cancel actions', () => {
  assert.deepEqual(workbenchRequest('mailbox/accounts'), { method: 'POST', path: '/provider-workbench/mailbox/accounts' })
  assert.deepEqual(workbenchRequest('sms/activations'), { method: 'POST', path: '/provider-workbench/sms/activations' })
  assert.deepEqual(workbenchRequest('sms/cancel'), { method: 'DELETE', path: '/provider-workbench/sms/activations' })
})

test('allocation and rental omit blank options and rental requires a service', () => {
  assert.deepEqual(buildWorkbenchPayload('mailbox/accounts', inputs({ provider_key: ' ' })), {})
  assert.deepEqual(buildWorkbenchPayload('mailbox/accounts', inputs({ provider_key: ' mail ' })), { provider_key: 'mail' })
  assert.throws(() => buildWorkbenchPayload('sms/activations', inputs({ service: ' ' })), /服务标识/)
  assert.deepEqual(buildWorkbenchPayload('sms/activations', inputs({ service: ' app ', country: ' ' })), { service: 'app' })
  assert.deepEqual(buildWorkbenchPayload('sms/activations', inputs({ service: ' app ', country: ' gb ', provider_key: ' text ' })),
    { service: 'app', country: 'gb', provider_key: 'text' })
})

test('mailbox waits distinguish session, saved resource and direct targets', () => {
  const options = { timeout: '60', keyword: ' confirm ', code_pattern: ' [0-9]+ ', ignore_existing: 'on' }
  assert.deepEqual(buildWorkbenchPayload('mailbox/wait-code', inputs({ ...options, session_id: ' mbx_a ' })), {
    session_id: 'mbx_a', timeout: 60, keyword: 'confirm', code_pattern: '[0-9]+', ignore_existing: true,
  })
  assert.deepEqual(buildWorkbenchPayload('mailbox/wait-link', inputs({ ...options, account_resource_id: '42' })), {
    account_resource_id: 42, timeout: 60, keyword: 'confirm', ignore_existing: true,
  })
  const direct = { provider_key: 'mail', email: 'a@example.org', external_id: 'ref' }
  assert.deepEqual(buildWorkbenchPayload('mailbox/wait-code', inputs({ ...direct, extra: '{"meta":[1]}', timeout: '120' })), {
    ...direct, extra: { meta: [1] }, timeout: 120, ignore_existing: false,
  })
  for (const name of ['email', 'external_id'] as const) {
    const target = { provider_key: 'mail', [name]: direct[name] }
    assert.deepEqual(buildWorkbenchPayload('mailbox/wait-link', inputs({ ...target, timeout: '1', extra: ' ', keyword: '' })),
      { ...target, timeout: 1, ignore_existing: false })
  }
})

test('mailbox rejects missing, ambiguous and incomplete targets', () => {
  const session = { session_id: 'mbx_a' }
  const account = { account_resource_id: '1' }
  const direct = { provider_key: 'mail', external_id: 'x' }
  for (const target of [{}, { ...session, ...account }, { ...session, ...direct }, { ...account, ...direct }]) {
    assert.throws(() => buildWorkbenchPayload('mailbox/wait-code', inputs({ ...target, timeout: '60' })), /目标/)
  }
  for (const id of ['', '0', '-1', '1.5', 'x', '9007199254740992']) {
    assert.throws(() => buildWorkbenchPayload('mailbox/wait-link', inputs({ account_resource_id: id })), /账号邮箱资源/)
  }
  assert.throws(() => buildWorkbenchPayload('mailbox/wait-code', inputs({ session_id: ' ' })), /会话/)
  assert.throws(() => buildWorkbenchPayload('mailbox/wait-code', inputs({ email: 'a@example.org' })), /服务商/)
  assert.throws(() => buildWorkbenchPayload('mailbox/wait-link', inputs({ provider_key: 'p', email: ' ' })), /邮箱或外部 ID/)
})

test('extra accepts only blank text or a JSON object', () => {
  assert.equal(parseWorkbenchExtra('  '), undefined)
  assert.deepEqual(parseWorkbenchExtra(' {} '), {})
  assert.throws(() => parseWorkbenchExtra('{'), /语法/)
  for (const extra of ['[]', 'null', 'true', '0', '"text"']) {
    assert.throws(() => buildWorkbenchPayload('mailbox/wait-link', inputs({ provider_key: 'mail', external_id: 'x', extra })), /对象/)
  }
})

test('SMS waits use one target and terminal actions ignore timeout and mailbox options', () => {
  const session = { session_id: 'sms_1' }
  const direct = { provider_key: 'sms', external_id: '000123' }
  for (const target of [session, direct]) {
    assert.deepEqual(buildWorkbenchPayload('sms/wait-code', inputs({ ...target, timeout: '120', keyword: 'ignored' })),
      { ...target, timeout: 120 })
    for (const action of ['sms/complete', 'sms/cancel'] as const) {
      assert.deepEqual(buildWorkbenchPayload(action, inputs({ ...target, timeout: '0' })), target)
    }
  }
  const invalid: Record<string, string>[] = [{}, { ...session, ...direct }, { account_resource_id: '9' }]
  for (const target of invalid) {
    assert.throws(() => buildWorkbenchPayload('sms/complete', inputs(target)), /目标/)
  }
  assert.throws(() => buildWorkbenchPayload('sms/cancel', inputs({ provider_key: 'sms', external_id: ' ' })), /外部 ID/)
  assert.throws(() => buildWorkbenchPayload('sms/wait-code', inputs({ external_id: 'x' })), /服务商/)
})

test('all waits accept only integer seconds from 1 through 180', () => {
  for (const action of ['mailbox/wait-code', 'mailbox/wait-link', 'sms/wait-code'] as const) {
    for (const timeout of ['', '0', '-1', '1.5', '181', 'Infinity', 'abc']) {
      assert.throws(() => buildWorkbenchPayload(action, inputs({ session_id: 'id', timeout })), /1–180/)
    }
    for (const timeout of ['1', '180']) {
      const result = buildWorkbenchPayload(action, inputs({ session_id: 'id', timeout }))
      assert.ok('timeout' in result && result.timeout === Number(timeout))
    }
  }
})
