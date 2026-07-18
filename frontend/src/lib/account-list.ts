export const ACCOUNT_PAGE_SIZE = 30
export const ACCOUNT_PAGE_SIZE_OPTIONS = [30, 50, 100] as const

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
  lifecycleStatus?: string
  validityStatus?: string
  plan?: string
  pageSize?: number
  sortBy?: AccountSortField
  sortOrder?: AccountSortOrder
}

function positiveInteger(value: number, fallback: number) {
  return Number.isFinite(value) && value > 0 ? Math.floor(value) : fallback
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
  if (input.lifecycleStatus) params.set('lifecycle_status', input.lifecycleStatus)
  if (input.validityStatus) params.set('validity_status', input.validityStatus)
  if (input.plan) params.set('plan', input.plan)
  return params
}

export function buildAccountDetailPath(accountId: number) {
  return `/accounts/${positiveInteger(accountId, 0)}`
}
