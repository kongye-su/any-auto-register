import assert from 'node:assert/strict'
import test from 'node:test'

import * as accountList from '../src/lib/account-list.ts'

const {
  ACCOUNT_PAGE_SIZE,
  ACCOUNT_PAGE_SIZE_STORAGE_KEY,
  buildAccountDetailPath,
  buildAccountListParams,
  clampAccountPage,
  getAccountPageCount,
  localDateTimeInputToIso,
  nextAccountSortState,
  normalizeAccountPageSize,
  normalizeAccountSortField,
  normalizeAccountSortOrder,
  readAccountPageSize,
  resolveAccountTimeRange,
  toLocalDateTimeInputValue,
  writeAccountPageSize,
} = accountList

test('account pages default to 30 rows and expose the supported sizes', () => {
  assert.equal(ACCOUNT_PAGE_SIZE, 30)
  assert.deepEqual(accountList.ACCOUNT_PAGE_SIZE_OPTIONS, [30, 50, 100])
})

test('buildAccountListParams includes the requested page and selected page size', () => {
  const params = buildAccountListParams({
    platform: 'grok',
    page: 3,
    pageSize: 50,
    email: 'needle@example.com',
    lifecycleStatus: 'trial',
    validityStatus: 'valid',
    plan: 'supergrok',
  })

  assert.equal(params.get('platform'), 'grok')
  assert.equal(params.get('page'), '3')
  assert.equal(params.get('page_size'), '50')
  assert.equal(params.get('email'), 'needle@example.com')
  assert.equal(params.get('lifecycle_status'), 'trial')
  assert.equal(params.get('validity_status'), 'valid')
  assert.equal(params.get('plan'), 'supergrok')
  assert.equal(params.get('sort_by'), 'created_at')
  assert.equal(params.get('sort_order'), 'desc')
})

test('buildAccountListParams includes explicit sort fields', () => {
  const params = buildAccountListParams({
    platform: 'cursor',
    page: 1,
    sortBy: 'email',
    sortOrder: 'asc',
  })

  assert.equal(params.get('sort_by'), 'email')
  assert.equal(params.get('sort_order'), 'asc')
})

test('account sort helpers normalize values and toggle order', () => {
  assert.equal(normalizeAccountSortField('email'), 'email')
  assert.equal(normalizeAccountSortField('unknown'), 'created_at')
  assert.equal(normalizeAccountSortOrder('asc'), 'asc')
  assert.equal(normalizeAccountSortOrder('sideways'), 'desc')
  assert.deepEqual(nextAccountSortState('created_at', 'desc', 'email'), {
    sortBy: 'email',
    sortOrder: 'asc',
  })
  assert.deepEqual(nextAccountSortState('email', 'asc', 'email'), {
    sortBy: 'email',
    sortOrder: 'desc',
  })
})

test('account page helpers keep navigation inside the available result pages', () => {
  assert.equal(getAccountPageCount(0), 1)
  assert.equal(getAccountPageCount(1000, 20), 50)
  assert.equal(clampAccountPage(0, 1000), 1)
  assert.equal(clampAccountPage(51, 1000, 20), 50)
  assert.equal(clampAccountPage(5, 1000), 5)
})

test('account details use the single-account endpoint', () => {
  assert.equal(typeof buildAccountDetailPath, 'function')
  assert.equal(buildAccountDetailPath(42), '/accounts/42')
})

test('buildAccountListParams includes created time range filters', () => {
  const params = buildAccountListParams({
    platform: 'grok',
    page: 1,
    createdAfter: '2026-07-18T01:00:00.000Z',
    createdBefore: '2026-07-18T12:00:00.000Z',
  })

  assert.equal(params.get('created_after'), '2026-07-18T01:00:00.000Z')
  assert.equal(params.get('created_before'), '2026-07-18T12:00:00.000Z')
})

test('account time presets resolve hour and day windows', () => {
  const now = new Date('2026-07-18T15:30:45.000Z')
  const threeHours = resolveAccountTimeRange('3h', { now })
  const today = resolveAccountTimeRange('today', { now })

  assert.equal(threeHours.preset, '3h')
  assert.equal(threeHours.label, '近3小时')
  assert.equal(threeHours.createdBefore, now.toISOString())
  assert.equal(
    threeHours.createdAfter,
    new Date(now.getTime() - 3 * 60 * 60 * 1000).toISOString(),
  )
  assert.equal(today.preset, 'today')
  assert.equal(today.label, '今天')

  const localStart = new Date(now.getFullYear(), now.getMonth(), now.getDate(), 0, 0, 0, 0)
  const localEnd = new Date(now.getFullYear(), now.getMonth(), now.getDate(), 23, 59, 59, 999)
  assert.equal(today.createdAfter, localStart.toISOString())
  assert.equal(today.createdBefore, localEnd.toISOString())
})

test('custom datetime inputs keep second precision', () => {
  const local = toLocalDateTimeInputValue(new Date(2026, 6, 18, 9, 8, 7))
  assert.equal(local, '2026-07-18T09:08:07')
  const iso = localDateTimeInputToIso(local)
  assert.equal(iso, new Date(2026, 6, 18, 9, 8, 7).toISOString())
})

test('account page size session helpers only accept supported sizes', () => {
  assert.equal(normalizeAccountPageSize(50), 50)
  assert.equal(normalizeAccountPageSize(999), ACCOUNT_PAGE_SIZE)
  assert.equal(normalizeAccountPageSize('nope'), ACCOUNT_PAGE_SIZE)

  const memory = new Map<string, string>()
  const storage = {
    getItem(key: string) {
      return memory.has(key) ? memory.get(key)! : null
    },
    setItem(key: string, value: string) {
      memory.set(key, value)
    },
  }

  assert.equal(readAccountPageSize(storage), ACCOUNT_PAGE_SIZE)
  assert.equal(writeAccountPageSize(100, storage), 100)
  assert.equal(memory.get(ACCOUNT_PAGE_SIZE_STORAGE_KEY), '100')
  assert.equal(readAccountPageSize(storage), 100)
  assert.equal(writeAccountPageSize(999, storage), ACCOUNT_PAGE_SIZE)
  assert.equal(readAccountPageSize(storage), ACCOUNT_PAGE_SIZE)
})

