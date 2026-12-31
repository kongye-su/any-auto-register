import { useCallback, useEffect, useRef, useState, type MouseEvent as ReactMouseEvent } from 'react'
import { getPlatforms, type PlatformInfo } from '@/lib/app-data'
import { ACCOUNT_PAGE_SIZE_OPTIONS, clampAccountPage, getAccountPageCount, getIdsInIndexRange, readAccountPageSize, toggleIdInSelection, toggleIdsInSelection, writeAccountPageSize } from '@/lib/account-list'
import { apiFetch } from '@/lib/utils'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card } from '@/components/ui/card'
import { formatTaskProgressLabel, getTaskStatusText, isActiveTaskStatus, TASK_STATUS_VARIANTS, type TaskSnapshot } from '@/lib/tasks'
import { TaskLogPanel } from '@/components/tasks/TaskLogPanel'
import { RefreshCw, Activity, ChevronLeft, ChevronRight, Square, Trash2, X } from 'lucide-react'

type TaskPage = { items: TaskSnapshot[]; total: number }

function formatError(error: string | null | undefined): string {
  if (!error) return ''
  try {
    if (error.startsWith('{') || error.startsWith('[')) {
      const parsed = JSON.parse(error)
      if (parsed.message) return parsed.message
      if (parsed.error) return parsed.error
      if (Array.isArray(parsed.errors) && parsed.errors.length > 0) {
        const first = parsed.errors[0]
        return first.message || first.kind || JSON.stringify(first).slice(0, 80)
      }
    }
  } catch {
    // not JSON
  }
  return error.length > 100 ? error.slice(0, 100) + '...' : error
}

function TaskDetailModal({
  task,
  onClose,
  onDone,
}: {
  task: TaskSnapshot
  onClose: () => void
  onDone?: (status: string) => void
}) {
  const taskId = String(task?.task_id || '')
  const title = task?.platform
    ? `${task.platform} · ${getTaskStatusText(task.status)}`
    : getTaskStatusText(task?.status || 'running')

  return (
    <div className="dialog-backdrop" onClick={onClose}>
      <div
        className="dialog-panel dialog-panel-md flex h-[min(820px,calc(100dvh-32px))] flex-col overflow-hidden"
        onClick={e => e.stopPropagation()}
        style={{ width: '100%', maxWidth: 720 }}
      >
        <div className="relative shrink-0 overflow-hidden border-b border-[var(--border)] px-6 py-4">
          <div className="pointer-events-none absolute inset-0 bg-[radial-gradient(circle_at_12%_0%,rgba(9,182,162,0.18),transparent_34%),linear-gradient(90deg,rgba(255,255,255,0.04),transparent)]" />
          <div className="relative flex items-start justify-between gap-4">
            <div className="min-w-0">
              <div className="mb-2 inline-flex rounded-full border border-[var(--border)] bg-[var(--chip-bg)] px-3 py-1 text-[11px] uppercase tracking-[0.18em] text-[var(--text-muted)]">
                Task Logs
              </div>
              <h2 className="truncate text-lg font-semibold text-[var(--text-primary)]">{title}</h2>
              <p className="mt-1 text-xs text-[var(--text-muted)]">任务执行日志</p>
            </div>
            <div className="flex items-center gap-2">
              <Badge variant={TASK_STATUS_VARIANTS[task?.status] || 'secondary'}>
                {getTaskStatusText(task?.status || 'running')}
              </Badge>
              <button
                onClick={onClose}
                className="rounded-full border border-[var(--border)] bg-[var(--bg-hover)] p-2 text-[var(--text-muted)] hover:text-[var(--text-primary)]"
              >
                <X className="h-4 w-4" />
              </button>
            </div>
          </div>
        </div>
        <div className="min-h-0 flex-1 overflow-hidden px-5 py-4">
          <TaskLogPanel taskId={taskId} onDone={onDone} defaultLevel="info" />
        </div>
        <div className="flex shrink-0 items-center justify-between border-t border-[var(--border)] px-6 py-3 text-xs text-[var(--text-muted)]">
          <span className="truncate pr-3">任务 ID: {taskId}</span>
          <Button variant="outline" size="sm" onClick={onClose}>
            关闭
          </Button>
        </div>
      </div>
    </div>
  )
}

export default function TaskHistory() {
  const [tasks, setTasks] = useState<TaskSnapshot[]>([])
  const [total, setTotal] = useState(0)
  const [page, setPage] = useState(1)
  const [pageSize, setPageSize] = useState<number>(() => readAccountPageSize())
  const [pageInput, setPageInput] = useState('1')
  const [platform, setPlatform] = useState('')
  const [status, setStatus] = useState('')
  const [platforms, setPlatforms] = useState<PlatformInfo[]>([])
  const [loading, setLoading] = useState(false)
  const [selectedIds, setSelectedIds] = useState<Set<string>>(new Set())
  const [dragSelect, setDragSelect] = useState<{ startIndex: number; endIndex: number } | null>(null)
  const dragSelectRef = useRef<{ startIndex: number; endIndex: number } | null>(null)
  const suppressClickRef = useRef(false)
  const [activeTask, setActiveTask] = useState<TaskSnapshot | null>(null)
  const [cancelling, setCancelling] = useState(false)
  const [deleting, setDeleting] = useState(false)

  const load = useCallback(async (
    selectedPlatform = platform,
    selectedStatus = status,
    currentPage = page,
    currentPageSize = pageSize,
  ) => {
    setLoading(true)
    try {
      const params = new URLSearchParams({
        page: String(currentPage),
        page_size: String(currentPageSize),
      })
      if (selectedPlatform) params.set('platform', selectedPlatform)
      if (selectedStatus) params.set('status', selectedStatus)
      const data: TaskPage = await apiFetch(`/tasks?${params}`)
      const nextItems = Array.isArray(data.items) ? data.items : []
      const nextTotal = Number(data.total || 0)
      setTasks(nextItems)
      setTotal(nextTotal)
      const normalizedPage = clampAccountPage(currentPage, nextTotal, currentPageSize)
      if (normalizedPage !== currentPage) setPage(normalizedPage)
    } finally {
      setLoading(false)
    }
  }, [platform, status, page, pageSize])

  useEffect(() => {
    getPlatforms()
      .then((data) => setPlatforms(data || []))
      .catch(() => setPlatforms([]))
  }, [])

  useEffect(() => {
    setPage(1)
    setSelectedIds(new Set())
  }, [platform, status])

  useEffect(() => {
    load(platform, status, page, pageSize)
  }, [platform, status, page, pageSize, load])

  useEffect(() => {
    setPageInput(String(page))
  }, [page])

  const pageIds = tasks.map(task => String(task.task_id))
  const allSelectedOnPage = pageIds.length > 0 && pageIds.every(id => selectedIds.has(id))
  const selectedCount = selectedIds.size
  const pageCount = getAccountPageCount(total, pageSize)
  const pageStart = total === 0 || tasks.length === 0 ? 0 : (page - 1) * pageSize + 1
  const pageEnd = total === 0 || tasks.length === 0 ? 0 : Math.min(total, (page - 1) * pageSize + tasks.length)

  const toggleOne = (id: string) => {
    setSelectedIds(prev => toggleIdInSelection(prev, id))
  }

  const togglePage = () => {
    setSelectedIds(prev => {
      const next = new Set(prev)
      if (allSelectedOnPage) pageIds.forEach(id => next.delete(id))
      else pageIds.forEach(id => next.add(id))
      return next
    })
  }

  const updateDragSelect = (next: { startIndex: number; endIndex: number } | null) => {
    dragSelectRef.current = next
    setDragSelect(next)
  }

  const beginRowDragSelect = (index: number, event: ReactMouseEvent) => {
    if (event.button !== 0) return
    const target = event.target as HTMLElement | null
    if (target?.closest('input, button, a, textarea, select, label')) return
    event.preventDefault()
    suppressClickRef.current = false
    updateDragSelect({ startIndex: index, endIndex: index })
  }

  const moveRowDragSelect = (index: number) => {
    const current = dragSelectRef.current
    if (!current) return
    if (current.endIndex === index) return
    if (current.startIndex !== index) suppressClickRef.current = true
    updateDragSelect({ startIndex: current.startIndex, endIndex: index })
  }

  const finishRowDragSelect = useCallback(() => {
    const current = dragSelectRef.current
    if (!current) return
    if (current.startIndex !== current.endIndex) {
      const ids = getIdsInIndexRange(pageIds, current.startIndex, current.endIndex)
      setSelectedIds(prev => toggleIdsInSelection(prev, ids))
      suppressClickRef.current = true
    }
    updateDragSelect(null)
  }, [pageIds])

  useEffect(() => {
    const onWindowMouseUp = () => {
      if (!dragSelectRef.current) return
      finishRowDragSelect()
    }
    window.addEventListener('mouseup', onWindowMouseUp)
    return () => window.removeEventListener('mouseup', onWindowMouseUp)
  }, [finishRowDragSelect])

  const previewSelectedIds = (() => {
    if (!dragSelect) return selectedIds
    const ids = getIdsInIndexRange(pageIds, dragSelect.startIndex, dragSelect.endIndex)
    return toggleIdsInSelection(selectedIds, ids)
  })()
  const previewSelectedCount = previewSelectedIds.size
  const allSelectedOnPagePreview = pageIds.length > 0 && pageIds.every(id => previewSelectedIds.has(id))

  const deleteTasksByIds = async (
    ids: string[],
    options?: { selectAll?: boolean; platform?: string; status?: string },
  ) => {
    if (deleting || loading) return false
    const unique = [...new Set(ids.map(id => String(id || '').trim()).filter(Boolean))]
    const selectAll = Boolean(options?.selectAll)
    if (!selectAll && unique.length === 0) return false

    setDeleting(true)
    try {
      await apiFetch('/tasks', {
        method: 'DELETE',
        body: JSON.stringify({
          ids: selectAll ? [] : unique,
          platform: options?.platform || '',
          status: options?.status || '',
        }),
      })
      if (selectAll) {
        setSelectedIds(new Set())
        setActiveTask(null)
      } else {
        setSelectedIds(prev => {
          const next = new Set(prev)
          unique.forEach(id => next.delete(id))
          return next
        })
        if (activeTask && unique.includes(String(activeTask.task_id))) {
          setActiveTask(null)
        }
      }
      await load()
      return true
    } catch (error) {
      window.alert(error instanceof Error && error.message ? error.message : '删除任务失败')
      return false
    } finally {
      setDeleting(false)
    }
  }

  const deleteOneTask = async (taskId: string) => {
    if (!confirm(`确认删除该任务？\n${taskId}`)) return
    try {
      await apiFetch(`/tasks/${taskId}`, { method: 'DELETE' })
      setSelectedIds(prev => {
        const next = new Set(prev)
        next.delete(taskId)
        return next
      })
      if (activeTask && String(activeTask.task_id) === taskId) setActiveTask(null)
      await load()
    } catch (error) {
      window.alert(error instanceof Error && error.message ? error.message : '删除任务失败')
    }
  }

  const deleteSelectedOrAllTasks = async () => {
    if (deleting || loading || cancelling) return

    const selected = [...selectedIds]
    if (selected.length > 0) {
      if (!confirm(`确认删除选中的 ${selected.length} 个任务？此操作不可撤销。`)) return
      await deleteTasksByIds(selected)
      return
    }

    if (total === 0) {
      window.alert('当前没有可删除的任务')
      return
    }

    const scopeLabel = platform || status
      ? `当前筛选下的全部 ${total} 个任务`
      : `全部 ${total} 个任务`
    if (!confirm(`确认删除${scopeLabel}？此操作不可撤销。`)) return
    await deleteTasksByIds([], {
      selectAll: true,
      platform,
      status,
    })
  }

  const succeeded = tasks.filter((t) => t.status === 'succeeded').length
  const failed = tasks.filter((t) => t.status === 'failed').length
  const running = tasks.filter((t) =>
    ['running', 'claimed', 'pending', 'cancel_requested'].includes(t.status)
  ).length
  const cancelActiveTasks = async () => {
    if (cancelling || loading) return

    const selected = [...selectedIds]
    let targetIds: string[] = []

    if (selected.length > 0) {
      targetIds = tasks
        .filter(task => selected.includes(String(task.task_id)) && isActiveTaskStatus(task.status))
        .map(task => String(task.task_id))
    } else {
      const activeStatuses = ['pending', 'claimed', 'running', 'cancel_requested']
      const collected = new Set<string>()
      for (const activeStatus of activeStatuses) {
        const params = new URLSearchParams({
          page: '1',
          page_size: '1000',
          status: activeStatus,
        })
        if (platform) params.set('platform', platform)
        const data: TaskPage = await apiFetch(`/tasks?${params}`)
        const items = Array.isArray(data?.items) ? data.items : []
        for (const task of items) {
          if (isActiveTaskStatus(task?.status)) collected.add(String(task.task_id))
        }
      }
      targetIds = [...collected]
    }

    if (targetIds.length === 0) {
      window.alert(selected.length > 0 ? '所选任务中没有正在运行的任务' : '当前没有正在运行的任务')
      return
    }

    const confirmText = selected.length > 0
      ? `确认停止选中的 ${targetIds.length} 个运行中任务？`
      : `确认停止全部 ${targetIds.length} 个运行中任务？`
    if (!confirm(confirmText)) return

    setCancelling(true)
    try {
      await Promise.allSettled(
        targetIds.map(id => apiFetch(`/tasks/${id}/cancellations`, { method: 'POST' })),
      )
      setSelectedIds(new Set())
      await load()
    } finally {
      setCancelling(false)
    }
  }

  const platformLabel = platform
    ? (platforms.find(item => item.name === platform)?.display_name || platform)
    : '全部平台'

  return (
    <div className="flex h-full min-h-0 flex-col gap-4 overflow-hidden">
      {activeTask && (
        <TaskDetailModal
          task={activeTask}
          onClose={() => setActiveTask(null)}
        />
      )}
      <Card className="shrink-0 bg-[var(--bg-pane)]/40 border border-[var(--border)] shadow-sm">
        <div className="flex flex-col md:flex-row md:items-center justify-between gap-4 px-5 py-4 border-b border-[var(--border)]/50">
          <div className="flex items-center gap-3">
            <h1 className="text-lg font-semibold tracking-tight text-[var(--text-primary)]">
              最近任务
            </h1>
            <div className="h-4 w-[1px] bg-[var(--border)]" />
            <div className="flex items-center gap-1.5 text-xs">
              <span className="text-[var(--text-muted)]">共 {total} 个</span>
              {total > pageSize && <span className="text-[var(--text-muted)]">第 {page}/{pageCount} 页</span>}
              <span className="flex items-center rounded-full bg-[var(--text-primary)]/10 px-2 py-0.5 font-medium text-[var(--text-primary)] ring-1 ring-inset ring-[var(--text-primary)]/20">
                {platformLabel}
              </span>
              {succeeded > 0 && (
                <span className="flex items-center rounded-full bg-emerald-500/10 px-2 py-0.5 font-medium text-emerald-500 ring-1 ring-inset ring-emerald-500/20">
                  成功 {succeeded}
                </span>
              )}
              {failed > 0 && (
                <span className="flex items-center rounded-full bg-red-500/10 px-2 py-0.5 font-medium text-red-500 ring-1 ring-inset ring-red-500/20">
                  失败 {failed}
                </span>
              )}
              {running > 0 && (
                <span className="flex items-center rounded-full bg-amber-500/10 px-2 py-0.5 font-medium text-amber-500 ring-1 ring-inset ring-amber-500/20">
                  进行中 {running}
                </span>
              )}
              {previewSelectedCount > 0 && (
                <span className="flex items-center rounded-full bg-[var(--text-primary)]/10 px-2 py-0.5 font-medium text-[var(--text-primary)] ring-1 ring-inset ring-[var(--text-primary)]/20">
                  已选 {previewSelectedCount}
                </span>
              )}
            </div>
          </div>
          <div className="flex items-center gap-2">
            <Button
              size="sm"
              variant="outline"
              onClick={() => load()}
              disabled={loading || cancelling}
              className="h-8 bg-transparent"
            >
              <RefreshCw className={`mr-1.5 h-3.5 w-3.5 ${loading ? 'animate-spin' : ''}`} />
              刷新
            </Button>
          </div>
        </div>

        <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-2 px-5 py-2.5 bg-[var(--bg-pane)]/20">
          <div className="flex min-w-0 flex-1 flex-wrap items-center gap-2">
            <select
              value={platform}
              onChange={(e) => setPlatform(e.target.value)}
              className="min-w-[120px] rounded-md border border-[var(--border)] bg-transparent py-1.5 pl-3 pr-8 text-sm text-[var(--text-primary)] transition-colors focus:border-[var(--text-primary)] focus:outline-none focus:ring-1 focus:ring-[var(--text-primary)]"
            >
              <option value="">全部平台</option>
              {platforms.map(item => (
                <option key={item.name} value={item.name}>{item.display_name}</option>
              ))}
            </select>
            <select
              value={status}
              onChange={(e) => setStatus(e.target.value)}
              className="min-w-[120px] rounded-md border border-[var(--border)] bg-transparent py-1.5 pl-3 pr-8 text-sm text-[var(--text-primary)] transition-colors focus:border-[var(--text-primary)] focus:outline-none focus:ring-1 focus:ring-[var(--text-primary)]"
            >
              <option value="">全部状态</option>
              <option value="running">运行中</option>
              <option value="succeeded">成功</option>
              <option value="failed">失败</option>
              <option value="cancelled">已取消</option>
              <option value="interrupted">已中断</option>
            </select>
            {(platform || status) && (
              <button
                onClick={() => { setPlatform(''); setStatus('') }}
                className="text-xs text-[var(--text-muted)] hover:text-[var(--text-primary)]"
              >
                清除
              </button>
            )}
          </div>
          <div className="flex shrink-0 items-center gap-2">
            <Button
              size="sm"
              variant="ghost"
              disabled={deleting || cancelling || loading || total === 0}
              className="h-8 px-2.5 text-red-500 hover:bg-red-500/10 hover:text-red-600"
              onClick={() => { void deleteSelectedOrAllTasks() }}
              title={selectedCount > 0 ? `删除选中的 ${selectedCount} 个任务` : '删除当前筛选下的全部任务'}
            >
              <Trash2 className={`mr-1.5 h-3.5 w-3.5 ${deleting ? 'animate-pulse' : ''}`} />
              {deleting
                ? '删除中...'
                : selectedCount > 0
                  ? `删除（${selectedCount}）`
                  : '删除'}
            </Button>
            <Button
              size="sm"
              variant="ghost"
              disabled={cancelling || loading || deleting}
              className="h-8 px-2.5 text-red-500 hover:bg-red-500/10 hover:text-red-600"
              onClick={() => { void cancelActiveTasks() }}
              title={selectedCount > 0 ? '停止所选任务中正在运行的任务' : '停止全部正在运行的任务'}
            >
              <Square className={`mr-1.5 h-3.5 w-3.5 ${cancelling ? 'animate-pulse' : ''}`} />
              {cancelling
                ? '停止中...'
                : selectedCount > 0
                  ? `停止（${selectedCount}）`
                  : '停止'}
            </Button>
          </div>
        </div>
      </Card>

      <Card className="min-h-0 flex-1 overflow-hidden p-0 border border-[var(--border)] shadow-sm">
        <div className="flex h-full min-h-0 flex-col">
          <div className="glass-table-wrap min-h-0 flex-1 overflow-auto">
            <table className="table-fixed w-full min-w-[960px] text-sm">
              <colgroup>
                <col className="w-10" />
                <col className="w-[14%]" />
                <col className="w-[12%]" />
                <col className="w-[12%]" />
                <col className="w-[12%]" />
                <col className="w-[14%]" />
                <col className="w-[18%]" />
                <col className="w-[120px]" />
              </colgroup>
              <thead className="sticky top-0 z-10 bg-[var(--bg-pane)]">
                <tr className="border-b border-[var(--border)] text-xs uppercase tracking-wider font-medium text-[var(--text-muted)]">
                  <th className="w-10 px-3 py-2 text-left">
                    <input
                      type="checkbox"
                      checked={allSelectedOnPagePreview}
                      onChange={togglePage}
                      className="checkbox-accent rounded-[3px] border-[var(--border)] focus:ring-[var(--text-primary)] focus:ring-offset-0 bg-transparent text-[var(--text-primary)]"
                    />
                  </th>
                  <th className="px-3 py-2 text-left">时间 (Time)</th>
                  <th className="px-3 py-2 text-left">平台</th>
                  <th className="px-3 py-2 text-left">状态</th>
                  <th className="px-3 py-2 text-left">进度</th>
                  <th className="px-3 py-2 text-left">成功 / 失败</th>
                  <th className="px-3 py-2 text-left">错误</th>
                  <th className="px-3 py-2 text-right">操作</th>
                </tr>
              </thead>
              <tbody>
                {tasks.length === 0 && (
                  <tr>
                    <td colSpan={8} className="px-4 py-24 text-center">
                      <div className="flex flex-col items-center justify-center space-y-3">
                        <div className="flex h-12 w-12 items-center justify-center rounded-full bg-[var(--bg-pane)] border border-[var(--border)] shadow-sm">
                          <Activity className="h-6 w-6 text-[var(--text-muted)]" />
                        </div>
                        <h3 className="text-sm font-medium text-[var(--text-primary)]">暂无任务</h3>
                        <p className="text-xs text-[var(--text-muted)] max-w-sm">
                          当前筛选条件下没有任务记录。可切换平台或状态后再试。
                        </p>
                      </div>
                    </td>
                  </tr>
                )}
                {tasks.map((task, index) => {
                  const taskId = String(task.task_id)
                  const success = task.success || 0
                  const errorCount = task.error_count || 0
                  const progressTotal = success + errorCount
                  const errorText = formatError(task.error)
                  const selected = previewSelectedIds.has(taskId)
                  return (
                    <tr
                      key={taskId}
                      className={`group border-b border-[var(--border)]/30 transition-colors cursor-pointer select-none ${
                        selected
                          ? 'bg-[var(--text-primary)]/[0.05]'
                          : 'hover:bg-[var(--text-primary)]/[0.02]'
                      }`}
                      onMouseDown={event => beginRowDragSelect(index, event)}
                      onMouseEnter={() => moveRowDragSelect(index)}
                      onClick={event => {
                        const target = event.target as HTMLElement | null
                        if (target?.closest('input, button, a, textarea, select, label')) return
                        if (suppressClickRef.current) {
                          suppressClickRef.current = false
                          return
                        }
                        toggleOne(taskId)
                      }}
                    >
                      <td className="px-3 py-2.5" onClick={e => e.stopPropagation()} onMouseDown={e => e.stopPropagation()}>
                        <input
                          type="checkbox"
                          checked={selected}
                          onChange={() => toggleOne(taskId)}
                          className="checkbox-accent rounded-[3px] border-[var(--border)] focus:ring-[var(--text-primary)] focus:ring-offset-0 bg-transparent text-[var(--text-primary)] transition-all opacity-40 group-hover:opacity-100 data-[state=checked]:opacity-100"
                        />
                      </td>
                      <td className="px-3 py-2.5 font-mono text-xs text-[var(--text-muted)] whitespace-nowrap align-top">
                        {task.created_at
                          ? new Date(task.created_at).toLocaleString('zh-CN', {
                              month: '2-digit',
                              day: '2-digit',
                              hour: '2-digit',
                              minute: '2-digit',
                              hour12: false,
                            })
                          : '-'}
                      </td>
                      <td className="px-3 py-2.5 align-top">
                        <Badge variant="secondary">{task.platform || '-'}</Badge>
                      </td>
                      <td className="px-3 py-2.5 align-top">
                        <Badge variant={TASK_STATUS_VARIANTS[task.status] || 'secondary'}>
                          {getTaskStatusText(task.status)}
                        </Badge>
                      </td>
                      <td className="px-3 py-2.5 text-xs text-[var(--text-secondary)] align-top">
                        {formatTaskProgressLabel(task.progress_detail)}
                      </td>
                      <td className="px-3 py-2.5 align-top">
                        <div className="flex items-center gap-2">
                          {progressTotal > 0 ? (
                            <>
                              <div className="flex h-1.5 w-16 overflow-hidden rounded-full bg-[var(--chip-bg)]">
                                {success > 0 && (
                                  <div
                                    className="h-full bg-emerald-500 rounded-full"
                                    style={{ width: `${(success / progressTotal) * 100}%` }}
                                  />
                                )}
                                {errorCount > 0 && (
                                  <div
                                    className="h-full bg-red-500 rounded-full"
                                    style={{ width: `${(errorCount / progressTotal) * 100}%` }}
                                  />
                                )}
                              </div>
                              <span className="text-xs text-[var(--text-muted)] whitespace-nowrap">
                                <span className="text-emerald-500">{success}</span>
                                {' / '}
                                <span className="text-red-500">{errorCount}</span>
                              </span>
                            </>
                          ) : (
                            <span className="text-xs text-[var(--text-muted)]">-</span>
                          )}
                        </div>
                      </td>
                      <td className="px-3 py-2.5 align-top">
                        {errorText ? (
                          <span
                            className="block max-w-full truncate text-xs text-red-500 cursor-default"
                            title={task.error || ''}
                          >
                            {errorText}
                          </span>
                        ) : (
                          <span className="text-xs text-[var(--text-muted)]">-</span>
                        )}
                      </td>
                      <td
                        className="px-3 py-2.5 align-top"
                        onClick={e => e.stopPropagation()}
                        onMouseDown={e => e.stopPropagation()}
                      >
                        <div className="flex items-center justify-end gap-1.5 opacity-70 group-hover:opacity-100 transition-opacity">
                          <button
                            type="button"
                            className="table-action-btn"
                            onClick={() => setActiveTask(task)}
                          >
                            详情
                          </button>
                          <button
                            type="button"
                            className="table-action-btn text-red-500 hover:text-red-600"
                            disabled={deleting || loading}
                            onClick={() => { void deleteOneTask(taskId) }}
                            title="删除任务"
                          >
                            <Trash2 className="h-3.5 w-3.5" />
                          </button>
                        </div>
                      </td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
          <div className="flex shrink-0 flex-col gap-2 border-t border-[var(--border)] bg-[var(--bg-pane)]/30 px-4 py-2.5 text-xs text-[var(--text-muted)] sm:flex-row sm:items-center sm:justify-between">
            <span>
              显示 {pageStart}-{pageEnd} / {total}
            </span>
            <div className="flex max-w-full flex-wrap items-center justify-end gap-2">
              <select
                aria-label="每页任务数"
                value={pageSize}
                onChange={event => {
                  const nextPageSize = writeAccountPageSize(Number(event.target.value))
                  setPageSize(nextPageSize)
                  setPage(1)
                }}
                className="h-7 max-w-full rounded-md border border-[var(--border)] bg-transparent px-2 text-xs text-[var(--text-secondary)] transition-colors focus:border-[var(--text-primary)] focus:outline-none focus:ring-1 focus:ring-[var(--text-primary)]"
              >
                {ACCOUNT_PAGE_SIZE_OPTIONS.map(option => (
                  <option key={option} value={option}>{option} 条/页</option>
                ))}
              </select>
              <Button
                variant="ghost"
                size="sm"
                className="h-7 w-7 p-0"
                disabled={loading || page <= 1}
                title="上一页"
                onClick={() => setPage(value => Math.max(1, value - 1))}
              >
                <ChevronLeft className="h-3.5 w-3.5" />
              </Button>
              <div className="flex items-center gap-1.5 font-medium text-[var(--text-secondary)]">
                <input
                  type="text"
                  inputMode="numeric"
                  pattern="[0-9]*"
                  aria-label="当前页码"
                  value={pageInput}
                  disabled={loading || pageCount <= 1}
                  onChange={event => setPageInput(event.target.value.replace(/[^0-9]/g, ''))}
                  onBlur={() => setPageInput(String(page))}
                  onKeyDown={event => {
                    if (event.key !== 'Enter') return
                    event.preventDefault()
                    const nextPage = clampAccountPage(Number(pageInput || page), total, pageSize)
                    setPageInput(String(nextPage))
                    if (nextPage !== page) setPage(nextPage)
                    ;(event.currentTarget as HTMLInputElement).blur()
                  }}
                  className="h-7 w-12 rounded-md border border-[var(--border)] bg-transparent px-1.5 text-center text-xs text-[var(--text-secondary)] transition-colors focus:border-[var(--text-primary)] focus:outline-none focus:ring-1 focus:ring-[var(--text-primary)] disabled:opacity-50"
                />
                <span className="min-w-8 text-center">/ {pageCount}</span>
              </div>
              <Button
                variant="ghost"
                size="sm"
                className="h-7 w-7 p-0"
                disabled={loading || page >= pageCount}
                title="下一页"
                onClick={() => setPage(value => Math.min(pageCount, value + 1))}
              >
                <ChevronRight className="h-3.5 w-3.5" />
              </Button>
            </div>
          </div>
        </div>
      </Card>
    </div>
  )
}
