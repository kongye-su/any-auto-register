import assert from 'node:assert/strict'
import test from 'node:test'

import {
  KEY_SCOPES, buildKeyPayload, buildQuery, buildSafeEmailPreview, buildWorkbenchPayload, keyStatus, logQueries, logsPath, pageBounds,
  parseIpWhitelist, providerError, toggleScope, workbenchDomain, workbenchPath, workbenchRequest, type KeyForm, type ProviderOption,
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

test('workbench routes mailbox browsing and every SMS operation to the management API', () => {
  for (const action of [
    'mailbox/accounts', 'mailbox/sessions', 'mailbox/messages', 'mailbox/messages/detail',
    'sms/activations', 'sms/wait-code', 'sms/complete',
  ] as const) {
    assert.deepEqual(workbenchRequest(action), { method: 'POST', path: '/provider-workbench/' + action })
  }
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

const genericMailbox: ProviderOption = {
  provider_type: 'mailbox', provider_key: 'generic', driver_type: 'generic_http_mailbox',
  label: 'Generic Mailbox', description: '', is_default: false, direct_fields: ['email', 'external_id'],
}
const directMailbox = { provider_key: 'generic', email: 'a@example.org', external_id: 'ref' }

test('mailbox list and detail use the same session, saved resource or direct target', () => {
  const targets = [
    { form: inputs({ session_id: ' mbx_a ' }), payload: { session_id: 'mbx_a' } },
    { form: inputs({ account_resource_id: '42' }), payload: { account_resource_id: 42 } },
    { form: inputs(directMailbox), payload: directMailbox },
  ]
  for (const { form, payload } of targets) {
    assert.deepEqual(buildWorkbenchPayload('mailbox/messages', form, genericMailbox), payload)
    const cursor = ' opaque+/cursor= '
    form.set('limit', '20')
    form.set('cursor', cursor)
    assert.deepEqual(buildWorkbenchPayload('mailbox/messages', form, genericMailbox), { ...payload, limit: 20, cursor })
    const message_id = ' opaque+message '
    form.set('message_id', message_id)
    assert.deepEqual(buildWorkbenchPayload('mailbox/messages/detail', form, genericMailbox), { ...payload, message_id })
  }
})

test('mailbox rejects missing or ambiguous targets, invalid limits and missing message IDs', () => {
  const session = { session_id: 'mbx_a' }
  const account = { account_resource_id: '1' }
  for (const target of [{}, { ...session, ...account }, { ...session, ...directMailbox }, { ...account, ...directMailbox }]) {
    assert.throws(() => buildWorkbenchPayload('mailbox/messages', inputs(target), genericMailbox), /目标/)
    assert.throws(() => buildWorkbenchPayload('mailbox/messages/detail', inputs(target), genericMailbox), /目标/)
  }
  assert.throws(() => buildWorkbenchPayload('mailbox/sessions', inputs({ ...session, ...directMailbox }), genericMailbox), /外部直连/)
  assert.throws(() => buildWorkbenchPayload('mailbox/messages', inputs({ account_resource_id: '0' })), /账号邮箱资源/)
  assert.throws(() => buildWorkbenchPayload('mailbox/messages', inputs({ ...session, limit: '1.5' })), /正整数/)
  assert.throws(() => buildWorkbenchPayload('mailbox/messages/detail', inputs({ ...session, message_id: ' ' })), /请选择邮件/)
})

test('mailbox binding requires every declared field and omits undeclared fields', () => {
  const mailboxForm = inputs({ provider_key: ' generic ', email: ' a@example.org ', external_id: ' ref ' })
  assert.deepEqual(buildWorkbenchPayload('mailbox/sessions', mailboxForm, genericMailbox), directMailbox)
  assert.throws(() => buildWorkbenchPayload('mailbox/sessions', mailboxForm), /请选择邮箱服务商/)
  for (const [name, error] of [['email', /请输入邮箱/], ['external_id', /请输入外部 ID/]] as const) {
    const onlyField = { ...genericMailbox, direct_fields: [name] }
    assert.deepEqual(buildWorkbenchPayload('mailbox/sessions', mailboxForm, onlyField),
      { provider_key: 'generic', [name]: directMailbox[name] })
    const incomplete = inputs({ ...directMailbox, [name]: ' ' })
    for (const action of ['mailbox/sessions', 'mailbox/messages', 'mailbox/messages/detail'] as const) {
      assert.throws(() => buildWorkbenchPayload(action, incomplete, genericMailbox), error)
      assert.throws(() => buildWorkbenchPayload(action, incomplete, onlyField), error)
    }
  }
  const labeled = { ...genericMailbox, direct_fields: ['external_id' as const], external_id_label: 'Inbox Token' }
  assert.throws(() => buildWorkbenchPayload('mailbox/sessions', inputs({ provider_key: 'generic' }), labeled), /请输入Inbox Token/)
})

test('Instant Mail accepts a temp-mail.io address alone or an external ID alone', () => {
  const instant = { ...genericMailbox, provider_key: 'instant', driver_type: 'instant_mail_api' }
  const emailTarget = { provider_key: 'instant', email: 'user@temp-mail.io' }
  assert.deepEqual(buildWorkbenchPayload('mailbox/sessions', inputs({ ...emailTarget, external_id: '' }), instant), emailTarget)
  assert.deepEqual(buildWorkbenchPayload('mailbox/messages', inputs(emailTarget), instant), emailTarget)
  const idTarget = { provider_key: 'instant', external_id: 'inbox-123' }
  assert.deepEqual(buildWorkbenchPayload('mailbox/sessions', inputs(idTarget), instant), idTarget)
  assert.throws(() => buildWorkbenchPayload('mailbox/sessions', inputs({ provider_key: 'instant' }), instant), /邮箱或外部 ID/)
})

test('HTML preview isolates script tags, event handlers and javascript URLs from execution', () => {
  const html = '<p>邮件正文</p><script>window.test = 1</script><img src=x onerror="window.test=2"><a href="javascript:window.test=3">链接</a>'
  const { sandbox, srcDoc } = buildSafeEmailPreview(html)
  assert.equal(sandbox, '')
  assert.match(srcDoc, /^<!doctype html><meta charset="utf-8"><meta http-equiv="Content-Security-Policy" content="default-src 'none'; base-uri 'none'; form-action 'none'">/)
  assert.match(srcDoc, /<p>邮件正文<\/p>/)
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

test('SMS waits accept only integer seconds from 1 through 180', () => {
  for (const timeout of ['', '0', '-1', '1.5', '181', 'Infinity', 'abc']) {
    assert.throws(() => buildWorkbenchPayload('sms/wait-code', inputs({ session_id: 'sms_1', timeout })), /1–180/)
  }
  for (const timeout of ['1', '180']) {
    const result = buildWorkbenchPayload('sms/wait-code', inputs({ session_id: 'sms_1', timeout }))
    assert.deepEqual(result, { session_id: 'sms_1', timeout: Number(timeout) })
  }
})
