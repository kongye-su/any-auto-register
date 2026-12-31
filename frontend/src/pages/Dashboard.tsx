import { useEffect, useState } from 'react'
import { apiFetch } from '@/lib/utils'
import { Card, CardHeader, CardTitle, CardContent } from '@/components/ui/card'
import { Badge, type BadgeProps } from '@/components/ui/badge'
import { Users, CheckCircle, Clock, XCircle, RefreshCw } from 'lucide-react'
import { Button } from '@/components/ui/button'

const PLATFORM_COLORS: Record<string, string> = {
  trae: 'text-blue-400',
  tavily: 'text-purple-400',
  cursor: 'text-emerald-400',
}

type Distribution = Record<string, number>

type AccountStats = {
  total: number
  by_platform: Distribution
  by_account_type: Distribution
  by_account_status: Distribution
  by_subscription_status: Distribution
  by_subscription_plan: Distribution
  by_credential_status: Distribution
  by_oauth_status: Distribution
}

const STATUS_VARIANT: Record<string, BadgeProps['variant']> = {
  with_credentials: 'default',
  trial: 'success',
  subscribed: 'success',
  expired: 'warning',
  invalid: 'danger',
  banned: 'danger',
  locked: 'warning',
  valid: 'success',
}

const STATUS_LABELS: Record<string, string> = {
  account_only: '仅账号',
  with_credentials: '含凭证',
  unchecked: '未检测',
  trial: '试用',
  subscribed: '订阅',
  expired: '过期',
  invalid: '失效',
  free: '免费',
  banned: '封禁',
  locked: '锁定',
  valid: '有效',
}

export default function Dashboard() {
  const [stats, setStats] = useState<AccountStats | null>(null)
  const [loading, setLoading] = useState(false)

  const load = async () => {
    setLoading(true)
    try {
      const data = await apiFetch('/accounts/stats')
      setStats(data)
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => { load() }, [])

  const statCards = [
    { label: '总账号数', value: stats?.total ?? '-', icon: Users, color: 'text-[var(--text-accent)]' },
    { label: '试用中', value: stats?.by_subscription_status.trial ?? 0, icon: Clock, color: 'text-amber-400' },
    { label: '已订阅', value: stats?.by_subscription_status.subscribed ?? 0, icon: CheckCircle, color: 'text-emerald-400' },
    { label: '失效账号', value: stats?.by_account_status.invalid ?? 0, icon: XCircle, color: 'text-red-400' },
  ]
  const platformEntries = Object.entries(stats?.by_platform || {})
  const totalCount = Math.max(Number(stats?.total || 0), 0)

  const renderStatusGroup = (title: string, values?: Distribution, isPlan = false) => (
    <div className="space-y-2">
      <div className="px-1 text-sm font-medium text-[var(--text-primary)]">{title}</div>
      {values && Object.keys(values).length > 0 ? Object.entries(values).map(([status, count]) => (
        <div key={status} className="flex items-center justify-between rounded-lg border border-[var(--border-soft)] bg-[var(--bg-pane)]/45 px-3 py-2.5">
          <Badge variant={isPlan ? 'secondary' : STATUS_VARIANT[status] || 'secondary'}>
            {isPlan ? status : STATUS_LABELS[status] || status}
          </Badge>
          <span className="text-sm text-[var(--text-secondary)]">{count}</span>
        </div>
      )) : (
        <div className="empty-state-panel">暂无数据</div>
      )}
    </div>
  )

  return (
    <div className="space-y-4">
      <div className="grid gap-2 sm:grid-cols-2 xl:grid-cols-4">
        {statCards.map(({ label, value, icon: Icon, color }) => (
          <div key={label} className="rounded-lg border border-[var(--border-soft)] bg-[var(--bg-pane)]/45 px-3 py-3">
            <div className="flex items-center justify-between gap-3">
              <div>
                <p className="text-[11px] tracking-[0.16em] text-[var(--text-muted)]">{label}</p>
                <p className="mt-1 text-xl font-semibold tracking-[-0.03em] text-[var(--text-primary)]">{value}</p>
              </div>
              <div className="flex h-9 w-9 items-center justify-center rounded-md border border-[var(--border-soft)] bg-[var(--chip-bg)]">
                <Icon className={`h-4.5 w-4.5 ${color} opacity-90`} />
              </div>
            </div>
          </div>
        ))}
      </div>

      <Card>
        <CardHeader className="flex-row items-center justify-between space-y-0">
          <CardTitle>平台分布</CardTitle>
          <Button variant="outline" size="sm" onClick={load} disabled={loading}>
            <RefreshCw className={`mr-1 h-4 w-4 ${loading ? 'animate-spin' : ''}`} />
            刷新
          </Button>
        </CardHeader>
        <CardContent className="space-y-3">
          {platformEntries.length > 0 ? platformEntries.map(([platform, count]) => {
            const countValue = Number(count) || 0
            const ratio = totalCount > 0 ? Math.round((countValue / totalCount) * 100) : 0
            return (
              <div key={platform} className="rounded-lg border border-[var(--border-soft)] bg-[var(--bg-pane)]/45 px-3 py-2.5">
                <div className="flex items-center justify-between gap-3">
                  <span className={`text-sm font-medium ${PLATFORM_COLORS[platform] || 'text-[var(--text-secondary)]'}`}>
                    {platform}
                  </span>
                  <span className="text-xs text-[var(--text-muted)]">{countValue} / {ratio}%</span>
                </div>
                <div className="progress-track mt-3">
                  <div className="progress-fill" style={{ width: `${ratio}%` }} />
                </div>
              </div>
            )
          }) : (
            <div className="empty-state-panel">{stats ? '暂无平台分布数据' : '正在加载统计数据...'}</div>
          )}
        </CardContent>
      </Card>

      <Card>
        <CardHeader><CardTitle>状态分布</CardTitle></CardHeader>
        <CardContent className="grid gap-4 xl:grid-cols-3">
          {renderStatusGroup('账号类型', stats?.by_account_type)}
          {renderStatusGroup('账号状态', stats?.by_account_status)}
          {renderStatusGroup('订阅状态', stats?.by_subscription_status)}
          {renderStatusGroup('订阅套餐', stats?.by_subscription_plan, true)}
          {renderStatusGroup('凭证状态', stats?.by_credential_status)}
          {renderStatusGroup('OAuth 状态', stats?.by_oauth_status)}
        </CardContent>
      </Card>
    </div>
  )
}
