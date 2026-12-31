export const ACCOUNT_PAGE_SIZE = 30
export const ACCOUNT_PAGE_SIZE_OPTIONS = [30, 50, 100] as const
export const ACCOUNT_PAGE_SIZE_STORAGE_KEY = 'list-page-size'

export const ACCOUNT_SORT_FIELDS = ['email', 'created_at'] as const
export type AccountSortField = (typeof ACCOUNT_SORT_FIELDS)[number]
export const ACCOUNT_SORT_ORDERS = ['asc', 'desc'] as const
export type AccountSortOrder = (typeof ACCOUNT_SORT_ORDERS)[number]
export const DEFAULT_ACCOUNT_SORT_FIELD: AccountSortField = 'created_at'
export const DEFAULT_ACCOUNT_SORT_ORDER: AccountSortOrder = 'desc'

export type AccountListParamsInput = {
  platform: string
  page: number
  email?: string
  accountType?: string
  accountStatus?: string
  subscriptionStatus?: string
  subscriptionPlan?: string
  credentialStatus?: string
  oauthStatus?: string
  pageSize?: number
  sortBy?: AccountSortField
  sortOrder?: AccountSortOrder
  createdAfter?: string
  createdBefore?: string
}

export const ACCOUNT_TIME_PRESETS = ['3h', '6h', '12h', 'today'] as const
export type AccountTimePreset = (typeof ACCOUNT_TIME_PRESETS)[number]

export type AccountTimeRangeValue = {
  preset: AccountTimePreset | 'custom' | ''
  createdAfter?: string
  createdBefore?: string
  label: string
}

function pad2(value: number) {
  return String(value).padStart(2, '0')
}

export function toLocalDateTimeInputValue(date: Date) {
  return [
    date.getFullYear(),
    pad2(date.getMonth() + 1),
    pad2(date.getDate()),
  ].join('-') + 'T' + [
    pad2(date.getHours()),
    pad2(date.getMinutes()),
    pad2(date.getSeconds()),
  ].join(':')
}

export function localDateTimeInputToIso(value?: string | null) {
  const raw = String(value || '').trim()
  if (!raw) return ''
  const match = raw.match(
    /^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})(?::(\d{2}))?$/,
  )
  if (!match) return ''
  const [, year, month, day, hour, minute, second = '0'] = match
  const date = new Date(
    Number(year),
    Number(month) - 1,
    Number(day),
    Number(hour),
    Number(minute),
    Number(second),
    0,
  )
  if (Number.isNaN(date.getTime())) return ''
  return date.toISOString()
}

export function isoToLocalDateTimeInputValue(value?: string | null) {
  const raw = String(value || '').trim()
  if (!raw) return ''
  const date = new Date(raw)
  if (Number.isNaN(date.getTime())) return ''
  return toLocalDateTimeInputValue(date)
}

export function formatAccountTimeRangeLabel(range: Pick<AccountTimeRangeValue, 'preset' | 'createdAfter' | 'createdBefore'>) {
  if (range.preset === '3h') return '近3小时'
  if (range.preset === '6h') return '近6小时'
  if (range.preset === '12h') return '近12小时'
  if (range.preset === 'today') return '今天'
  if (range.createdAfter || range.createdBefore) {
    const start = range.createdAfter ? isoToLocalDateTimeInputValue(range.createdAfter).replace('T', ' ') : '不限'
    const end = range.createdBefore ? isoToLocalDateTimeInputValue(range.createdBefore).replace('T', ' ') : '不限'
    return `${start} ~ ${end}`
  }
  return '全部时间'
}

export function resolveAccountTimeRange(
  preset: AccountTimePreset | 'custom' | '',
  options?: {
    now?: Date
    customAfterLocal?: string
    customBeforeLocal?: string
  },
): AccountTimeRangeValue {
  const now = options?.now ? new Date(options.now) : new Date()
  if (preset === '3h' || preset === '6h' || preset === '12h') {
    const hours = preset === '3h' ? 3 : preset === '6h' ? 6 : 12
    const after = new Date(now.getTime() - hours * 60 * 60 * 1000)
    return {
      preset,
      createdAfter: after.toISOString(),
      createdBefore: now.toISOString(),
      label: formatAccountTimeRangeLabel({ preset }),
    }
  }
  if (preset === 'today') {
    const start = new Date(now.getFullYear(), now.getMonth(), now.getDate(), 0, 0, 0, 0)
    const end = new Date(now.getFullYear(), now.getMonth(), now.getDate(), 23, 59, 59, 999)
    return {
      preset,
      createdAfter: start.toISOString(),
      createdBefore: end.toISOString(),
      label: formatAccountTimeRangeLabel({ preset }),
    }
  }
  if (preset === 'custom') {
    const createdAfter = localDateTimeInputToIso(options?.customAfterLocal)
    const createdBefore = localDateTimeInputToIso(options?.customBeforeLocal)
    return {
      preset: 'custom',
      createdAfter: createdAfter || undefined,
      createdBefore: createdBefore || undefined,
      label: formatAccountTimeRangeLabel({
        preset: 'custom',
        createdAfter: createdAfter || undefined,
        createdBefore: createdBefore || undefined,
      }),
    }
  }
  return {
    preset: '',
    label: formatAccountTimeRangeLabel({ preset: '' }),
  }
}

function positiveInteger(value: number, fallback: number) {
  return Number.isFinite(value) && value > 0 ? Math.floor(value) : fallback
}

export function normalizeAccountPageSize(value: unknown, fallback = ACCOUNT_PAGE_SIZE) {
  const size = positiveInteger(Number(value), fallback)
  return (ACCOUNT_PAGE_SIZE_OPTIONS as readonly number[]).includes(size) ? size : fallback
}

export function readAccountPageSize(storage?: Pick<Storage, 'getItem'> | null) {
  try {
    const source = storage ?? (typeof sessionStorage === 'undefined' ? null : sessionStorage)
    if (!source) return ACCOUNT_PAGE_SIZE
    return normalizeAccountPageSize(source.getItem(ACCOUNT_PAGE_SIZE_STORAGE_KEY), ACCOUNT_PAGE_SIZE)
  } catch {
    return ACCOUNT_PAGE_SIZE
  }
}

export function writeAccountPageSize(value: number, storage?: Pick<Storage, 'setItem'> | null) {
  const size = normalizeAccountPageSize(value, ACCOUNT_PAGE_SIZE)
  try {
    const source = storage ?? (typeof sessionStorage === 'undefined' ? null : sessionStorage)
    if (!source) return size
    source.setItem(ACCOUNT_PAGE_SIZE_STORAGE_KEY, String(size))
  } catch {
    // Ignore storage write failures (private mode / disabled storage).
  }
  return size
}

export function getAccountPageCount(total: number, pageSize = ACCOUNT_PAGE_SIZE) {
  const safeTotal = Math.max(0, positiveInteger(total, 0))
  const safePageSize = positiveInteger(pageSize, ACCOUNT_PAGE_SIZE)
  return Math.max(1, Math.ceil(safeTotal / safePageSize))
}

export function clampAccountPage(page: number, total: number, pageSize = ACCOUNT_PAGE_SIZE) {
  const pageCount = getAccountPageCount(total, pageSize)
  return Math.min(Math.max(positiveInteger(page, 1), 1), pageCount)
}

export function normalizeAccountSortField(value?: string | null): AccountSortField {
  return ACCOUNT_SORT_FIELDS.includes(value as AccountSortField)
    ? (value as AccountSortField)
    : DEFAULT_ACCOUNT_SORT_FIELD
}

export function normalizeAccountSortOrder(value?: string | null): AccountSortOrder {
  return ACCOUNT_SORT_ORDERS.includes(value as AccountSortOrder)
    ? (value as AccountSortOrder)
    : DEFAULT_ACCOUNT_SORT_ORDER
}

export function nextAccountSortState(
  currentField: AccountSortField,
  currentOrder: AccountSortOrder,
  nextField: AccountSortField,
): { sortBy: AccountSortField; sortOrder: AccountSortOrder } {
  if (currentField === nextField) {
    return {
      sortBy: currentField,
      sortOrder: currentOrder === 'asc' ? 'desc' : 'asc',
    }
  }
  return {
    sortBy: nextField,
    sortOrder: nextField === 'email' ? 'asc' : DEFAULT_ACCOUNT_SORT_ORDER,
  }
}

export function buildAccountListParams(input: AccountListParamsInput) {
  const sortBy = normalizeAccountSortField(input.sortBy)
  const sortOrder = normalizeAccountSortOrder(input.sortOrder)
  const params = new URLSearchParams({
    platform: input.platform,
    page: String(positiveInteger(input.page, 1)),
    page_size: String(positiveInteger(input.pageSize || ACCOUNT_PAGE_SIZE, ACCOUNT_PAGE_SIZE)),
    sort_by: sortBy,
    sort_order: sortOrder,
  })
  if (input.email) params.set('email', input.email)
  if (input.accountType) params.set('account_type', input.accountType)
  if (input.accountStatus) params.set('account_status', input.accountStatus)
  if (input.subscriptionStatus) params.set('subscription_status', input.subscriptionStatus)
  if (input.subscriptionPlan) params.set('subscription_plan', input.subscriptionPlan)
  if (input.credentialStatus) params.set('credential_status', input.credentialStatus)
  if (input.oauthStatus) params.set('oauth_status', input.oauthStatus)
  if (input.createdAfter) params.set('created_after', input.createdAfter)
  if (input.createdBefore) params.set('created_before', input.createdBefore)
  return params
}

export function buildAccountDetailPath(accountId: number) {
  return `/accounts/${positiveInteger(accountId, 0)}`
}

export function buildAccountActionPath(accountId: number, actionId: string) {
  return `${buildAccountDetailPath(accountId)}/actions/${encodeURIComponent(actionId)}`
}

export function getInclusiveIndexRange(startIndex: number, endIndex: number): [number, number] {
  const start = Number.isFinite(startIndex) ? Math.floor(startIndex) : 0
  const end = Number.isFinite(endIndex) ? Math.floor(endIndex) : 0
  return start <= end ? [start, end] : [end, start]
}

export function getIdsInIndexRange<T>(ids: T[], startIndex: number, endIndex: number): T[] {
  const [from, to] = getInclusiveIndexRange(startIndex, endIndex)
  if (ids.length === 0) return []
  const safeFrom = Math.max(0, from)
  const safeTo = Math.min(ids.length - 1, to)
  if (safeFrom > safeTo) return []
  return ids.slice(safeFrom, safeTo + 1)
}

export function addIdsToSelection<T>(previous: Iterable<T>, ids: Iterable<T>) {
  const next = new Set(previous)
  for (const id of ids) next.add(id)
  return next
}

export function toggleIdInSelection<T>(previous: Iterable<T>, id: T) {
  const next = new Set(previous)
  if (next.has(id)) next.delete(id)
  else next.add(id)
  return next
}

export function toggleIdsInSelection<T>(previous: Iterable<T>, ids: Iterable<T>) {
  const next = new Set(previous)
  for (const id of ids) {
    if (next.has(id)) next.delete(id)
    else next.add(id)
  }
  return next
}

