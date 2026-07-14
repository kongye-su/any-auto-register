import assert from 'node:assert/strict'
import test from 'node:test'

import * as accountList from '../src/lib/account-list.ts'

const {
  ACCOUNT_PAGE_SIZE,
  buildAccountListParams,
  clampAccountPage,
  getAccountPageCount,
} = accountList

test('account pages default to 20 rows and expose the supported sizes', () => {
  assert.equal(ACCOUNT_PAGE_SIZE, 20)
  assert.deepEqual(accountList.ACCOUNT_PAGE_SIZE_OPTIONS, [20, 50, 100])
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
})

test('account page helpers keep navigation inside the available result pages', () => {
  assert.equal(getAccountPageCount(0), 1)
  assert.equal(getAccountPageCount(1000, 20), 50)
  assert.equal(clampAccountPage(0, 1000), 1)
  assert.equal(clampAccountPage(51, 1000, 20), 50)
  assert.equal(clampAccountPage(5, 1000), 5)
})
