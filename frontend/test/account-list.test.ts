import assert from 'node:assert/strict'
import test from 'node:test'

import * as accountList from '../src/lib/account-list.ts'

const {
  ACCOUNT_PAGE_SIZE,
  buildAccountDetailPath,
  buildAccountListParams,
  clampAccountPage,
  getAccountPageCount,
  nextAccountSortState,
  normalizeAccountSortField,
  normalizeAccountSortOrder,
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
