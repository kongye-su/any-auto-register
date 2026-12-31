import assert from 'node:assert/strict'
import test from 'node:test'

import * as accountList from '../src/lib/account-list.ts'

const {
  ACCOUNT_PAGE_SIZE,
  ACCOUNT_PAGE_SIZE_STORAGE_KEY,
  buildAccountActionPath,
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
  getInclusiveIndexRange,
  getIdsInIndexRange,
  addIdsToSelection,
  toggleIdInSelection,
  toggleIdsInSelection,
} = accountList

test('buildAccountActionPath uses the account ID and encodes the action', () => {
  assert.equal(buildAccountActionPath(42, 'check status'), '/accounts/42/actions/check%20status')
})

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
    accountType: 'with_credentials',
    accountStatus: 'unchecked',
    subscriptionStatus: 'trial',
    subscriptionPlan: 'supergrok',
    credentialStatus: 'valid',
    oauthStatus: 'expired',
  })

  assert.equal(params.get('platform'), 'grok')
  assert.equal(params.get('page'), '3')
  assert.equal(params.get('page_size'), '50')
  assert.equal(params.get('email'), 'needle@example.com')
  assert.equal(params.get('account_type'), 'with_credentials')
  assert.equal(params.get('account_status'), 'unchecked')
  assert.equal(params.get('subscription_status'), 'trial')
  assert.equal(params.get('subscription_plan'), 'supergrok')
  assert.equal(params.get('credential_status'), 'valid')
  assert.equal(params.get('oauth_status'), 'expired')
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

test('drag range selection helpers pick inclusive ids and invert selection in range', () => {
  assert.deepEqual(getInclusiveIndexRange(4, 1), [1, 4])
  assert.deepEqual(getIdsInIndexRange([10, 20, 30, 40, 50], 1, 3), [20, 30, 40])
  assert.deepEqual(getIdsInIndexRange([10, 20, 30], 2, 0), [10, 20, 30])
  assert.deepEqual(getIdsInIndexRange([10, 20], 5, 8), [])

  const merged = addIdsToSelection([1, 2], getIdsInIndexRange([1, 2, 3, 4], 1, 3))
  assert.deepEqual([...merged].sort((a, b) => a - b), [1, 2, 3, 4])

  // Drag range invert: previously selected ids become unselected, unselected become selected.
  const inverted = toggleIdsInSelection([2, 9], getIdsInIndexRange([1, 2, 3, 4], 0, 2))
  assert.deepEqual([...inverted].sort((a, b) => a - b), [1, 3, 9])

  assert.deepEqual([...toggleIdInSelection([1, 2], 2)].sort((a, b) => a - b), [1])
  assert.deepEqual([...toggleIdInSelection([1], 3)].sort((a, b) => a - b), [1, 3])
})
