import { useEffect, useMemo, useRef, useState } from 'react'
import * as SelectPrimitive from '@radix-ui/react-select'

import { API_BASE, apiFetch } from '@/lib/utils'
import { formatTaskProgressLabel, getTaskStatusText, isTerminalTaskStatus } from '@/lib/tasks'
import { Check, ChevronDown } from 'lucide-react'

export type TaskLogLevel = 'debug' | 'info' | 'warning' | 'error'

const LOG_LEVEL_RANK: Record<string, number> = {
  debug: 10,
  info: 20,
  warning: 30,
  warn: 30,
  error: 40,
}

const LOG_LEVEL_OPTIONS: Array<{ value: TaskLogLevel; label: string }> = [
  { value: 'debug', label: 'Debug' },
  { value: 'info', label: 'Info' },
  { value: 'warning', label: 'Warning' },
  { value: 'error', label: 'Error' },
]

type TaskLogEntry = {
  id: number
  line: string
  level: string
  message?: string
}

function normalizeLevel(level?: string | null): string {
  const value = String(level || 'info').trim().toLowerCase()
  if (value === 'warn') return 'warning'
  if (value in LOG_LEVEL_RANK) return value
  return 'info'
}

function levelRank(level?: string | null) {
  return LOG_LEVEL_RANK[normalizeLevel(level)] ?? LOG_LEVEL_RANK.info
}

function shouldShowLevel(level: string | undefined, minLevel: TaskLogLevel) {
  return levelRank(level) >= levelRank(minLevel)
}

function lineTone(level: string) {
  const normalized = normalizeLevel(level)
  if (normalized === 'error') {
    return 'border-red-500/25 bg-red-500/10 text-red-700 dark:text-red-300'
  }
  if (normalized === 'warning') {
    return 'border-amber-500/25 bg-amber-500/10 text-amber-800 dark:text-amber-300'
  }
  if (normalized === 'debug') {
    return 'border-[var(--border)] bg-[var(--bg-hover)] text-[var(--text-muted)]'
  }
  return 'border-[var(--border)] bg-[var(--bg-card)] text-[var(--text-secondary)]'
}

export function TaskLogPanel({
  taskId,
  onDone,
  defaultLevel = 'info',
}: {
  taskId: string
  onDone?: (status: string) => void
  defaultLevel?: TaskLogLevel
}) {
  const [entries, setEntries] = useState<TaskLogEntry[]>([])
  const [task, setTask] = useState<any | null>(null)
  const [doneStatus, setDoneStatus] = useState<string | null>(null)
  const [levelFilter, setLevelFilter] = useState<TaskLogLevel>(defaultLevel)
  const bottomRef = useRef<HTMLDivElement>(null)
  const seenEventIdsRef = useRef<Set<number>>(new Set())
  const cursorRef = useRef(0)
  const doneRef = useRef(false)
  const onDoneRef = useRef(onDone)
  const sseHealthyRef = useRef(false)
  const eventSourceRef = useRef<EventSource | null>(null)
  const entrySeqRef = useRef(0)

  useEffect(() => {
    onDoneRef.current = onDone
  }, [onDone])

  useEffect(() => {
    setLevelFilter(defaultLevel)
  }, [defaultLevel, taskId])

  useEffect(() => {
    if (!taskId) return

    let cancelled = false
    let pollTimer: number | null = null

    seenEventIdsRef.current = new Set()
    cursorRef.current = 0
    doneRef.current = false
    sseHealthyRef.current = false
    entrySeqRef.current = 0
    setEntries([])
    setTask(null)
    setDoneStatus(null)

    const markDone = (status: string) => {
      if (doneRef.current) return
      doneRef.current = true
      sseHealthyRef.current = false
      eventSourceRef.current?.close()
      eventSourceRef.current = null
      if (pollTimer !== null) {
        window.clearInterval(pollTimer)
        pollTimer = null
      }
      setDoneStatus(status)
      onDoneRef.current?.(status)
    }

    const pushEvent = (payload: any) => {
      if (cancelled) return

      const eventId = Number(payload?.id || 0)
      const seenBefore = eventId > 0 && seenEventIdsRef.current.has(eventId)
      if (eventId > 0 && !seenBefore) {
        seenEventIdsRef.current.add(eventId)
        cursorRef.current = Math.max(cursorRef.current, eventId)
      }

      const line = String(payload?.line || payload?.message || '').trim()
      if (line && !seenBefore) {
        entrySeqRef.current += 1
        const entry: TaskLogEntry = {
          id: eventId || entrySeqRef.current,
          line,
          level: normalizeLevel(payload?.level),
          message: payload?.message,
        }
        setEntries(prev => [...prev, entry])
      }

      if (payload?.done) {
        markDone(payload.status || 'succeeded')
      }
    }

    const loadHistory = async () => {
      // Page through all historical events first so completed tasks render fully.
      let since = 0
      // Hard stop prevents runaway loops on a bad backend.
      for (let page = 0; page < 100; page += 1) {
        const data = await apiFetch(`/tasks/${taskId}/events?since=${since}&limit=500`)
        const items = Array.isArray(data.items) ? data.items : []
        if (items.length === 0) break
        for (const item of items) pushEvent(item)
        const lastId = Number(items[items.length - 1]?.id || since)
        if (lastId <= since) break
        since = lastId
        if (items.length < 500) break
      }
    }

    const startStream = () => {
      if (cancelled || doneRef.current) return
      const es = new EventSource(`${API_BASE}/tasks/${taskId}/logs/stream?since=${cursorRef.current}`)
      eventSourceRef.current = es
      es.onopen = () => {
        sseHealthyRef.current = true
      }
      es.onmessage = (e) => {
        sseHealthyRef.current = true
        try {
          pushEvent(JSON.parse(e.data))
        } catch {
          // ignore malformed chunks
        }
      }
      es.onerror = () => {
        // Stream end is normal for finished tasks; fall back to REST polling only while running.
        sseHealthyRef.current = false
        es.close()
        if (eventSourceRef.current === es) eventSourceRef.current = null
      }
    }

    const bootstrap = async () => {
      try {
        const latest = await apiFetch(`/tasks/${taskId}`)
        if (cancelled) return
        setTask(latest)
        await loadHistory()
        if (cancelled) return

        if (isTerminalTaskStatus(latest.status)) {
          markDone(latest.status)
          return
        }

        // Live tasks: stream new events, with REST polling as fallback.
        startStream()
        pollTimer = window.setInterval(async () => {
          if (cancelled || doneRef.current || sseHealthyRef.current) return
          try {
            const data = await apiFetch(`/tasks/${taskId}/events?since=${cursorRef.current}&limit=500`)
            for (const item of data.items || []) pushEvent(item)
            const latestTask = await apiFetch(`/tasks/${taskId}`)
            if (cancelled) return
            setTask(latestTask)
            if (isTerminalTaskStatus(latestTask.status)) markDone(latestTask.status)
          } catch {
            // passive
          }
        }, 1000)
      } catch {
        // If bootstrap fails, still try stream so running tasks can recover.
        if (!cancelled && !doneRef.current) startStream()
      }
    }

    bootstrap()

    return () => {
      cancelled = true
      sseHealthyRef.current = false
      eventSourceRef.current?.close()
      eventSourceRef.current = null
      if (pollTimer !== null) window.clearInterval(pollTimer)
    }
  }, [taskId])

  const visibleEntries = useMemo(
    () => entries.filter(entry => shouldShowLevel(entry.level, levelFilter)),
    [entries, levelFilter],
  )

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: 'smooth' })
  }, [visibleEntries.length, levelFilter])

  const currentStatus = doneStatus || task?.status || 'running'
  const progress = task?.progress_detail || {}
  const progressTotal = Number(progress.total || 0)
  const progressCurrent = Number(progress.current || 0)
  const progressPercent = progressTotal > 0 ? Math.min(100, Math.round((progressCurrent / progressTotal) * 100)) : 0
  const resultErrors = Array.isArray(task?.result?.errors) ? task.result.errors : []
  const errorText = task?.error || resultErrors[0] || ''
  const statusTone =
    currentStatus === 'succeeded' ? 'border-emerald-500/30 bg-emerald-500/10 text-emerald-700 dark:text-emerald-300' :
    currentStatus === 'failed' ? 'border-red-500/30 bg-red-500/10 text-red-700 dark:text-red-300' :
    currentStatus === 'cancelled' || currentStatus === 'interrupted' ? 'border-amber-500/30 bg-amber-500/10 text-amber-800 dark:text-amber-300' :
    'border-sky-500/30 bg-sky-500/10 text-sky-700 dark:text-sky-300'

  const copyLogs = () => {
    navigator.clipboard?.writeText(visibleEntries.map(entry => entry.line).join('\n')).catch(() => {})
  }

  return (
    <div className="flex h-full min-h-0 flex-col gap-3 overflow-hidden">
      <div className="shrink-0 space-y-3">
        <div className="grid gap-3 md:grid-cols-3">
          <div className={`rounded-xl border px-4 py-3 ${statusTone}`}>
            <div className="text-[11px] uppercase tracking-[0.18em] opacity-70">Status</div>
            <div className="mt-1 text-sm font-semibold">{getTaskStatusText(currentStatus)}</div>
          </div>
          <div className="rounded-xl border border-[var(--border)] bg-[var(--bg-hover)] px-4 py-3">
            <div className="text-[11px] uppercase tracking-[0.18em] text-[var(--text-muted)]">Progress</div>
            <div className="mt-1 text-sm font-semibold text-[var(--text-primary)]">{formatTaskProgressLabel(progress)}</div>
          </div>
          <div className="rounded-xl border border-[var(--border)] bg-[var(--bg-hover)] px-4 py-3">
            <div className="text-[11px] uppercase tracking-[0.18em] text-[var(--text-muted)]">Events</div>
            <div className="mt-1 text-sm font-semibold text-[var(--text-primary)]">
              {visibleEntries.length}/{entries.length} 条日志
            </div>
          </div>
        </div>

        <div className="h-2 overflow-hidden rounded-full bg-[var(--bg-hover)] ring-1 ring-[var(--border)]">
          <div
            className={`h-full rounded-full transition-all duration-500 ${
              currentStatus === 'failed' ? 'bg-red-400' :
              currentStatus === 'succeeded' ? 'bg-emerald-400' :
              'bg-sky-400'
            }`}
            style={{ width: `${progressTotal > 0 ? progressPercent : (isTerminalTaskStatus(currentStatus) ? 100 : 18)}%` }}
          />
        </div>

        {errorText ? (
          <div className="rounded-xl border border-red-500/30 bg-red-500/10 px-4 py-3 text-sm text-red-700 dark:text-red-300">
            <div className="mb-1 font-semibold">失败原因</div>
            <div className="break-words text-red-700/90 dark:text-red-300/90">{errorText}</div>
          </div>
        ) : null}

        <div className="relative z-20 flex flex-wrap items-center justify-between gap-3 border-t border-[var(--border)]/60 pt-3">
          <div>
            <div className="text-[11px] uppercase tracking-[0.18em] text-[var(--text-muted)]">Live Log</div>
            <div className="mt-1 text-sm font-medium text-[var(--text-primary)]">执行日志</div>
          </div>
          <div className="relative z-20 flex items-center gap-2">
            <SelectPrimitive.Root
              value={levelFilter}
              onValueChange={value => setLevelFilter(value as TaskLogLevel)}
            >
              <SelectPrimitive.Trigger
                aria-label="日志等级"
                className="flex h-8 w-[124px] items-center justify-between rounded-md border border-[var(--border)] bg-[var(--bg-card)] px-3 text-xs text-[var(--text-primary)] transition-colors focus:border-[var(--text-primary)] focus:outline-none focus:ring-1 focus:ring-[var(--text-primary)]"
              >
                <SelectPrimitive.Value />
                <SelectPrimitive.Icon asChild>
                  <ChevronDown className="h-3.5 w-3.5 shrink-0 text-[var(--text-muted)]" />
                </SelectPrimitive.Icon>
              </SelectPrimitive.Trigger>
              <SelectPrimitive.Portal>
                <SelectPrimitive.Content
                  position="popper"
                  sideOffset={4}
                  className="z-50 min-w-[var(--radix-select-trigger-width)] overflow-hidden rounded-md border border-[var(--border)] bg-[var(--bg-card)] p-1 shadow-lg"
                >
                  <SelectPrimitive.Viewport>
                    {LOG_LEVEL_OPTIONS.map(option => (
                      <SelectPrimitive.Item
                        key={option.value}
                        value={option.value}
                        className="relative flex h-8 cursor-default select-none items-center rounded-sm py-1.5 pl-8 pr-3 text-xs text-[var(--text-primary)] outline-none data-[highlighted]:bg-[var(--bg-hover)]"
                      >
                        <SelectPrimitive.ItemIndicator className="absolute left-2 flex items-center">
                          <Check className="h-3.5 w-3.5" />
                        </SelectPrimitive.ItemIndicator>
                        <SelectPrimitive.ItemText>{option.label}</SelectPrimitive.ItemText>
                      </SelectPrimitive.Item>
                    ))}
                  </SelectPrimitive.Viewport>
                </SelectPrimitive.Content>
              </SelectPrimitive.Portal>
            </SelectPrimitive.Root>
            <button
              type="button"
              onClick={copyLogs}
              className="h-8 rounded-md border border-[var(--border)] bg-[var(--bg-hover)] px-3 text-xs text-[var(--text-secondary)] hover:text-[var(--text-primary)]"
            >
              复制日志
            </button>
          </div>
        </div>
      </div>

      <div className="relative z-0 min-h-0 flex-1 overflow-hidden rounded-xl border border-[var(--border)] bg-[var(--bg-input)]">
        <div className="h-full overflow-y-auto p-4 font-mono text-xs">
          {entries.length === 0 && (
            <div className="flex h-full min-h-[220px] items-center justify-center rounded-xl border border-dashed border-[var(--border)] text-[var(--text-muted)]">
              等待任务日志...
            </div>
          )}
          {entries.length > 0 && visibleEntries.length === 0 && (
            <div className="flex h-full min-h-[220px] items-center justify-center rounded-xl border border-dashed border-[var(--border)] text-[var(--text-muted)]">
              当前 level 筛选下没有日志
            </div>
          )}
          <div className="space-y-1.5">
            {visibleEntries.map((entry) => (
              <div
                key={entry.id}
                className={`rounded-lg border px-3 py-2 leading-5 ${lineTone(entry.level)}`}
              >
                <div className="mb-1 text-[10px] font-semibold uppercase tracking-[0.14em] opacity-80">{normalizeLevel(entry.level)}</div>
                <div className="break-words whitespace-pre-wrap">{entry.line}</div>
              </div>
            ))}
          </div>
          <div ref={bottomRef} />
        </div>
      </div>
    </div>
  )
}
