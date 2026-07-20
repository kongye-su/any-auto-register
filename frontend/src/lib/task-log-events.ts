export const TASK_LOG_PAGE_SIZE = 50

export type TaskLogEventQuery = {
  taskId: string
  since?: number
  before?: number | null
  limit?: number
}

export function buildTaskEventsPath(input: TaskLogEventQuery) {
  const params = new URLSearchParams()
  const since = Math.max(0, Math.floor(Number(input.since || 0)))
  const limit = Math.max(1, Math.floor(Number(input.limit || TASK_LOG_PAGE_SIZE)))
  if (since > 0) params.set('since', String(since))
  if (input.before !== undefined && input.before !== null) {
    params.set('before', String(Math.max(0, Math.floor(Number(input.before)))))
  }
  params.set('limit', String(limit))
  return `/tasks/${encodeURIComponent(input.taskId)}/events?${params.toString()}`
}

export function sortEventsByIdAsc<T extends { id: number }>(items: T[]) {
  return [...items].sort((a, b) => a.id - b.id)
}

export function mergeTaskLogEvents<T extends { id: number }>(current: T[], incoming: T[]) {
  if (!incoming.length) return current
  const map = new Map<number, T>()
  for (const item of current) {
    if (item.id > 0) map.set(item.id, item)
  }
  for (const item of incoming) {
    if (item.id > 0) map.set(item.id, item)
  }
  return sortEventsByIdAsc([...map.values()])
}

export function shouldLoadOlderLogs(input: {
  scrollTop: number
  loadingOlder: boolean
  hasOlder: boolean
  threshold?: number
}) {
  if (input.loadingOlder || !input.hasOlder) return false
  return input.scrollTop <= (input.threshold ?? 24)
}

export function isNearBottom(input: {
  scrollTop: number
  clientHeight: number
  scrollHeight: number
  threshold?: number
}) {
  const threshold = input.threshold ?? 48
  return input.scrollTop + input.clientHeight >= input.scrollHeight - threshold
}
