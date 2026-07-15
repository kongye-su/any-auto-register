export const ACCOUNT_PAGE_SIZE = 30
export const ACCOUNT_PAGE_SIZE_OPTIONS = [30, 50, 100] as const

export type AccountListParamsInput = {
  platform: string
  page: number
  email?: string
  lifecycleStatus?: string
  validityStatus?: string
  plan?: string
  pageSize?: number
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

export function buildAccountListParams(input: AccountListParamsInput) {
  const params = new URLSearchParams({
    platform: input.platform,
    page: String(positiveInteger(input.page, 1)),
    page_size: String(positiveInteger(input.pageSize || ACCOUNT_PAGE_SIZE, ACCOUNT_PAGE_SIZE)),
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
