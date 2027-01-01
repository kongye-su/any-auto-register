import { clampAccountPage, getAccountPageCount, isoToLocalDateTimeInputValue, localDateTimeInputToIso } from './account-list.ts'

export const SESSION_TYPES = ['mailbox', 'sms'] as const
export const PROVIDER_TYPES = [...SESSION_TYPES, 'captcha', 'proxy', 'vision'] as const
export const KEY_SCOPES: readonly string[] = [...PROVIDER_TYPES, '*']
export const SESSION_STATUSES = ['active', 'completed', 'cancelled', 'expired', 'failed'] as const

export type ApiKeyItem = {
  id: number
  name: string
  api_key: string
  key_preview: string
  scopes: string[]
  ip_whitelist: string[]
  enabled: boolean
  expires_at: string | null
  last_used_at: string | null
  created_at: string
  updated_at: string
  today_calls: number
  total_calls: number
}

export type ProviderStats = {
  total_calls: number
  success_calls: number
  success_rate: number
  avg_latency_ms: number
  active_sessions: number
}

type ProviderRecord = {
  api_key_id: number | null
  api_key_name: string | null
  provider_type: string
  provider_key: string
  created_at: string
}

export type CallLogItem = ProviderRecord & {
  id: number
  request_id: string
  session_id: string | null
  method: string
  path: string
  action: string
  status_code: number
  latency_ms: number
  client_ip: string
  error: string
  request_summary: Record<string, unknown>
  response_summary: Record<string, unknown>
}

export type SessionItem = ProviderRecord & {
  id: string
  external_id: string
  resource_value: string
  status: string
  result: Record<string, unknown>
  expires_at: string
  closed_at: string | null
}

export type ProviderPage<T> = { items: T[]; total: number; page: number; page_size: number }

export type WorkbenchDomain = typeof SESSION_TYPES[number]
export type WorkbenchAction = 'mailbox/accounts' | 'mailbox/wait-code' | 'mailbox/wait-link'
  | 'sms/activations' | 'sms/wait-code' | 'sms/complete' | 'sms/cancel'

export type DirectField = 'email' | 'external_id'

export function workbenchRequest(action: WorkbenchAction) {
  if (action === 'sms/cancel') return { method: 'DELETE', path: '/provider-workbench/sms/activations' }
  return { method: 'POST', path: '/provider-workbench/' + action }
}

export type ProviderOption = {
  provider_type: string
  provider_key: string
  driver_type?: string
  label: string
  description: string
  is_default: boolean
  direct_fields?: DirectField[]
  external_id_label?: string
}

export function mailboxDirectFields(provider?: Pick<ProviderOption, 'direct_fields'> | null): DirectField[] {
  return provider?.direct_fields?.length ? provider.direct_fields : ['email', 'external_id']
}

export type AccountResourceItem = {
  id: number
  account_id: number
  account_email: string
  platform: string
  provider_type: string
  provider_key: string
  resource_id: string
  resource_value: string
}

export function workbenchDomain(sessionId: string | null): WorkbenchDomain {
  return sessionId?.trim().startsWith('sms_') ? 'sms' : 'mailbox'
}

function field(form: FormData, name: string) {
  return form.get(name)?.toString().trim() || ''
}

function workbenchTarget(form: FormData, sms: boolean, directFields?: DirectField[]) {
  const session = form.has('session_id')
  const account = form.has('account_resource_id')
  const direct = ['provider_key', 'external_id', 'email'].some(name => form.has(name))
  if ([session, account, direct].filter(Boolean).length !== 1 || (sms && account)) {
    throw new Error('请选择且仅选择一个有效目标')
  }
  if (session) {
    const session_id = field(form, 'session_id')
    if (!session_id) throw new Error('请选择已有会话')
    return { session_id }
  }
  if (account) {
    const account_resource_id = Number(field(form, 'account_resource_id'))
    if (!Number.isSafeInteger(account_resource_id) || account_resource_id < 1) throw new Error('请选择账号邮箱资源')
    return { account_resource_id }
  }
  const provider_key = field(form, 'provider_key')
  const external_id = field(form, 'external_id')
  if (!provider_key) throw new Error('请选择服务商')
  if (sms) {
    if (!external_id) throw new Error('请输入外部 ID')
    return { provider_key, external_id }
  }
  const email = field(form, 'email')
  if (directFields?.length === 1) {
    if (directFields[0] === 'email' && !email) throw new Error('请输入邮箱')
    if (directFields[0] === 'external_id' && !external_id) throw new Error('请输入外部 ID')
  } else if (!email && !external_id) throw new Error('请输入邮箱或外部 ID')
  return { provider_key, ...(email && { email }), ...(external_id && { external_id }) }
}

export function buildWorkbenchPayload(action: WorkbenchAction, form: FormData, directFields?: DirectField[]) {
  if (action === 'mailbox/accounts' || action === 'sms/activations') {
    const provider_key = field(form, 'provider_key')
    const provider = provider_key ? { provider_key } : {}
    if (action === 'mailbox/accounts') return provider
    const service = field(form, 'service')
    if (!service) throw new Error('请输入接码服务标识')
    const country = field(form, 'country')
    return { ...provider, service, ...(country && { country }) }
  }
  const target = workbenchTarget(form, action.startsWith('sms/'), directFields)
  if (action === 'sms/complete' || action === 'sms/cancel') return target
  const timeout = Number(field(form, 'timeout'))
  if (!Number.isInteger(timeout) || timeout < 1 || timeout > 180) throw new Error('超时时间必须是 1–180 秒的整数')
  if (action === 'sms/wait-code') return { ...target, timeout }
  const keyword = field(form, 'keyword')
  const code_pattern = action === 'mailbox/wait-code' && field(form, 'code_pattern')
  return {
    ...target, timeout, ignore_existing: form.has('ignore_existing'),
    ...(keyword && { keyword }), ...(code_pattern && { code_pattern }),
  }
}

export function buildQuery(filters: Record<string, string | number | null | undefined>) {
  const params = new URLSearchParams()
  for (const [name, value] of Object.entries(filters)) {
    const text = String(value ?? '').trim()
    if (text) params.set(name, text)
  }
  return params.size ? '?' + params.toString() : ''
}

export function logsPath(filters: { api_key_id?: number; session_id?: string }) {
  return '/logs' + buildQuery(filters)
}

export function workbenchPath(sessionId: string) {
  return '/workbench' + buildQuery({ session_id: sessionId })
}

export function logQueries(params: URLSearchParams) {
  const sessions = params.get('tab') === 'sessions' && !params.get('session_id')
  const api_key_id = params.get('api_key_id')
  const days = params.get('days') || '30'
  const page = Number(params.get('page'))
  const shared = {
    api_key_id,
    provider_type: params.get('provider_type'),
    page: Number.isSafeInteger(page) && page > 0 ? page : 1,
    page_size: 30,
  }
  const list = sessions
    ? '/provider-api/sessions' + buildQuery({ ...shared, status: params.get('status') })
    : '/provider-api/logs' + buildQuery({
      ...shared, days, status_group: params.get('status_group'), status_code: params.get('status_code'),
      request_id: params.get('request_id'), session_id: params.get('session_id'),
    })
  return { sessions, list, days, stats: '/provider-api/stats' + buildQuery({ api_key_id, days }) }
}

export function parseIpWhitelist(text: string) {
  return text.split(/[,，\r\n]+/).map(entry => entry.trim()).filter(Boolean)
}

export function toggleScope(scopes: string[], scope: string) {
  if (scopes.includes(scope)) return scopes.filter(item => item !== scope)
  if (scope === '*') return ['*']
  return [...scopes.filter(item => item !== '*'), scope]
}

export type KeyForm = {
  name: string
  scopes: string[]
  whitelist: string
  expiration: 'never' | 'custom' | number
  customDate: string
}

export function buildKeyPayload(form: KeyForm, original?: Pick<ApiKeyItem, 'expires_at'>) {
  const name = form.name.trim()
  if (!name) throw new Error('请输入密钥名称')
  if (!form.scopes.length || form.scopes.some(scope => !KEY_SCOPES.includes(scope))) {
    throw new Error('请选择有效的权限范围')
  }
  const scopes = form.scopes.includes('*') ? ['*'] : form.scopes
  const fields = { name, scopes, ip_whitelist: parseIpWhitelist(form.whitelist) }
  if (form.expiration === 'never') return { ...fields, expires_at: null }
  if (form.expiration === 'custom') {
    const expires_at = localDateTimeInputToIso(form.customDate)
    if (!expires_at) throw new Error('请选择过期时间')
    // Preserve fractional seconds when editing other fields.
    if (original && form.customDate === isoToLocalDateTimeInputValue(original.expires_at)) return fields
    return { ...fields, expires_at }
  }
  if (!Number.isSafeInteger(form.expiration) || form.expiration <= 0) throw new Error('过期天数必须为正整数')
  return { ...fields, expires_in_days: form.expiration }
}

export function keyStatus(key: Pick<ApiKeyItem, 'enabled' | 'expires_at'>, now = Date.now()) {
  if (key.expires_at && Date.parse(key.expires_at) <= now) return 'expired'
  return key.enabled ? 'active' : 'disabled'
}

export function pageBounds(page: number, total: number, pageSize: number) {
  const current = clampAccountPage(page, total, pageSize)
  const count = getAccountPageCount(total, pageSize)
  return { current, count, start: total ? (current - 1) * pageSize + 1 : 0, end: Math.min(current * pageSize, total) }
}

export function providerError(error: unknown): string {
  const message = error instanceof Error ? error.message : String(error)
  try {
    const body = JSON.parse(message)
    if (Array.isArray(body.detail)) return body.detail.map((entry: { msg: string }) => entry.msg).join('、') || message
    const detail = body.detail ?? body.message ?? body.error
    if (typeof detail === 'string') return detail
  } catch {
    // apiFetch also returns plain text errors.
  }
  return message
}
