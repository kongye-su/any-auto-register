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
