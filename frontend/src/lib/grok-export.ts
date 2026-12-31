export const GROK_EXPORT_MODES = [
  {
    value: 'grok',
    label: '完整备份',
    description: '导出账号、凭据和 OAuth Token，可重新导入本系统。',
  },
  {
    value: 'any2api',
    label: 'Any2API',
    description: '导出 Any2API admin.json 兼容配置。',
  },
  {
    value: 'grok-sso',
    label: 'SSO',
    description: '导出文本文件，每行保存一个 SSO Cookie。',
  },
  {
    value: 'grok-cpa',
    label: 'CPA',
    description: '将 OAuth Token 完整账号的 xai-*.json 文件打包为 ZIP。',
  },
] as const

export type GrokExportMode = (typeof GROK_EXPORT_MODES)[number]['value']

export type GrokExportFilters = {
  accountType: string
  accountStatus: string
  subscriptionStatus: string
  subscriptionPlan: string
  credentialStatus: string
  oauthStatus: string
  search: string
}

export function buildGrokExportRequest(
  format: GrokExportMode,
  selectedIds: number[],
  filters: GrokExportFilters,
) {
  const hasSelection = selectedIds.length > 0
  return {
    platform: 'grok',
    format,
    ids: hasSelection ? selectedIds : [],
    select_all: !hasSelection,
    account_type: hasSelection ? null : filters.accountType || null,
    account_status: hasSelection ? null : filters.accountStatus || null,
    subscription_status: hasSelection ? null : filters.subscriptionStatus || null,
    subscription_plan: hasSelection ? null : filters.subscriptionPlan || null,
    credential_status: hasSelection ? null : filters.credentialStatus || null,
    oauth_status: hasSelection ? null : filters.oauthStatus || null,
    search_filter: hasSelection ? null : filters.search || null,
  }
}
