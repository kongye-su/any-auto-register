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
  lifecycleStatus: string
  validityStatus: string
  plan: string
  search: string
}

export function buildGrokExportRequest(
  selectedIds: number[],
  filters: GrokExportFilters,
) {
  const hasSelection = selectedIds.length > 0
  return {
    platform: 'grok',
    ids: hasSelection ? selectedIds : [],
    select_all: !hasSelection,
    lifecycle_status_filter: hasSelection ? null : filters.lifecycleStatus || null,
    validity_status_filter: hasSelection ? null : filters.validityStatus || null,
    plan_filter: hasSelection ? null : filters.plan || null,
    search_filter: hasSelection ? null : filters.search || null,
  }
}
