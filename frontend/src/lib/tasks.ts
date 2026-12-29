import type { BadgeProps } from '@/components/ui/badge'

export type TaskSnapshot<Result = { errors?: string[]; cashier_urls?: string[] }> = {
  task_id: string
  platform: string
  status: string
  progress_detail?: { current?: number; total?: number }
  success?: number
  error_count?: number
  error?: string | null
  created_at?: string | null
  result?: Result | null
}

export const TASK_STATUS_VARIANTS: Record<string, BadgeProps['variant']> = {
  pending: 'secondary',
  claimed: 'secondary',
  running: 'default',
  succeeded: 'success',
  failed: 'danger',
  interrupted: 'warning',
  cancel_requested: 'warning',
  cancelled: 'warning',
}

export const TERMINAL_TASK_STATUSES = new Set([
  'succeeded',
  'failed',
  'interrupted',
  'cancelled',
])

export function isTerminalTaskStatus(status: string) {
  return TERMINAL_TASK_STATUSES.has(status)
}

export const ACTIVE_TASK_STATUSES = new Set([
  'pending',
  'claimed',
  'running',
  'cancel_requested',
])

export function isActiveTaskStatus(status: string) {
  return ACTIVE_TASK_STATUSES.has(status)
}

export function formatTaskProgressLabel(progress?: { current?: number | string | null; total?: number | string | null } | null) {
  const current = Number(progress?.current || 0)
  const total = Number(progress?.total || 0)
  if (!Number.isFinite(current) && !Number.isFinite(total)) return '0/0'
  return `${Number.isFinite(current) ? current : 0}/${Number.isFinite(total) ? total : 0}`
}

export function getTaskStatusText(status: string) {
  switch (status) {
    case 'succeeded':
      return '已完成'
    case 'failed':
      return '失败'
    case 'interrupted':
      return '已中断'
    case 'cancelled':
      return '已取消'
    case 'cancel_requested':
      return '取消中'
    case 'running':
      return '执行中'
    case 'claimed':
      return '已领取'
    case 'pending':
      return '排队中'
    default:
      return status
  }
}
