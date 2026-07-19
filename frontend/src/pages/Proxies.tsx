import { useEffect, useMemo, useState } from 'react'
import { apiFetch } from '@/lib/utils'
import { ACCOUNT_PAGE_SIZE_OPTIONS, clampAccountPage, getAccountPageCount, readAccountPageSize, writeAccountPageSize } from '@/lib/account-list'
import { Card } from '@/components/ui/card'
import { Button } from '@/components/ui/button'
import { Badge } from '@/components/ui/badge'
import { Plus, Trash2, RefreshCw, ToggleLeft, ToggleRight, ChevronLeft, ChevronRight } from 'lucide-react'

type ProxyItem = {
  id: number
  url: string
  region?: string
  success_count?: number
  fail_count?: number
  is_active?: boolean
}

export default function Proxies() {
  const [proxies, setProxies] = useState<ProxyItem[]>([])
  const [newProxy, setNewProxy] = useState('')
  const [region, setRegion] = useState('')
  const [checking, setChecking] = useState(false)
  const [page, setPage] = useState(1)
  const [pageSize, setPageSize] = useState<number>(() => readAccountPageSize())
  const [pageInput, setPageInput] = useState('1')

  const load = () => apiFetch('/proxies').then((items: ProxyItem[]) => {
    setProxies(Array.isArray(items) ? items : [])
  })

  useEffect(() => { load() }, [])

  useEffect(() => {
    setPageInput(String(page))
  }, [page])

  useEffect(() => {
    setPage(current => clampAccountPage(current, proxies.length, pageSize))
  }, [proxies.length, pageSize])

  const add = async () => {
    if (!newProxy.trim()) return
    const lines = newProxy.trim().split('\n').map(l => l.trim()).filter(Boolean)
    if (lines.length > 1) {
      await apiFetch('/proxies/bulk', {
        method: 'POST',
        body: JSON.stringify({ proxies: lines, region }),
      })
    } else {
      await apiFetch('/proxies', {
        method: 'POST',
        body: JSON.stringify({ url: lines[0], region }),
      })
    }
    setNewProxy('')
    load()
  }

  const del = async (id: number) => {
    await apiFetch(`/proxies/${id}`, { method: 'DELETE' })
    load()
  }

  const toggle = async (id: number) => {
    await apiFetch(`/proxies/${id}/toggle`, { method: 'PATCH' })
    load()
  }

  const check = async () => {
    setChecking(true)
    await apiFetch('/proxies/check', { method: 'POST' })
    setTimeout(() => {
      load()
      setChecking(false)
    }, 3000)
  }

  const deleteAll = async () => {
    if (!window.confirm('确定删除全部代理条目吗？此操作不可恢复。')) return
    await apiFetch('/proxies', { method: 'DELETE' })
    load()
  }

  const deleteInvalid = async () => {
    if (!window.confirm('确定删除成功次数小于失败次数的代理吗？')) return
    await apiFetch('/proxies/invalid', { method: 'DELETE' })
    load()
  }

  const total = proxies.length
  const pageCount = getAccountPageCount(total, pageSize)
  const safePage = clampAccountPage(page, total, pageSize)
  const pageStart = total === 0 ? 0 : (safePage - 1) * pageSize + 1
  const pageEnd = total === 0 ? 0 : Math.min(total, safePage * pageSize)
  const pageItems = useMemo(() => {
    const start = (safePage - 1) * pageSize
    return proxies.slice(start, start + pageSize)
  }, [proxies, safePage, pageSize])

  const activeCount = proxies.filter((item) => item.is_active).length
  const totalSuccess = proxies.reduce((sum, item) => sum + Number(item.success_count || 0), 0)
  const totalFail = proxies.reduce((sum, item) => sum + Number(item.fail_count || 0), 0)

  return (
    <div className="grid h-full min-h-0 grid-rows-[auto_minmax(0,1fr)] gap-3 overflow-hidden">
      <Card className="shrink-0 overflow-hidden p-2.5">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex flex-wrap items-center gap-2">
            <div className="text-sm font-semibold text-[var(--text-primary)]">代理资源</div>
            <Badge variant="default">总量 {total}</Badge>
            <Badge variant="secondary">活跃 {activeCount}</Badge>
            <Badge variant="secondary">成功 {totalSuccess}</Badge>
            <Badge variant="secondary">失败 {totalFail}</Badge>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <Button variant="destructive" size="sm" onClick={deleteAll}>
              <Trash2 className="mr-1.5 h-4 w-4" />
              删除全部
            </Button>
            <Button variant="destructive" size="sm" onClick={deleteInvalid}>
              <Trash2 className="mr-1.5 h-4 w-4" />
              删除失效代理
            </Button>
            <Button variant="outline" size="sm" onClick={check} disabled={checking}>
              <RefreshCw className={`h-4 w-4 mr-1.5 ${checking ? 'animate-spin' : ''}`} />
              检测全部
            </Button>
          </div>
        </div>
      </Card>

      <div className="grid min-h-0 grid-rows-[minmax(0,34%)_minmax(0,1fr)] gap-3 overflow-hidden xl:grid-cols-[300px_minmax(0,1fr)] xl:grid-rows-[minmax(0,1fr)] 2xl:grid-cols-[330px_minmax(0,1fr)]">
        <Card className="h-full min-h-0 overflow-auto bg-[var(--bg-pane)]/60 p-3">
          <div className="space-y-3">
            <div>
              <div className="text-[11px] uppercase tracking-[0.18em] text-[var(--text-muted)]">新增</div>
              <div className="mt-1 text-sm font-medium text-[var(--text-primary)]">添加代理或批量导入</div>
            </div>
            <textarea
              value={newProxy}
              onChange={e => setNewProxy(e.target.value)}
              placeholder="http://user:pass@host:port"
              rows={4}
              className="control-surface control-surface-mono resize-none"
            />
            <input
              value={region}
              onChange={e => setRegion(e.target.value)}
              placeholder="地区标签 (如 US, SG)"
              className="control-surface"
            />
            <div className="rounded-lg border border-[var(--border-soft)] bg-[var(--bg-pane)]/45 px-3 py-2 text-xs leading-5 text-[var(--text-secondary)]">
              支持单条录入或多行批量导入。
            </div>
            <Button onClick={add} className="w-full">
              <Plus className="h-4 w-4 mr-1.5" />
              添加到代理池
            </Button>
          </div>
        </Card>

        <Card className="grid h-full min-h-0 min-w-0 grid-rows-[minmax(0,1fr)] overflow-hidden border border-[var(--border)] p-0 shadow-sm">
          <div className="grid min-h-0 grid-rows-[auto_minmax(0,1fr)_auto] overflow-hidden">
            <div className="shrink-0 border-b border-[var(--border)] px-4 py-2.5 text-sm font-medium text-[var(--text-primary)]">
              代理列表
            </div>
            <div className="glass-table-wrap min-h-0 overflow-auto overscroll-contain">
              <table className="w-full table-fixed text-sm">
                <colgroup>
                  <col />
                  <col className="w-[64px]" />
                  <col className="w-[96px]" />
                  <col className="w-[76px]" />
                  <col className="w-[152px]" />
                </colgroup>
                <thead className="sticky top-0 z-10 bg-[var(--bg-pane)]">
                  <tr className="border-b border-[var(--border)] text-[var(--text-muted)]">
                    <th className="px-4 py-2.5 text-left">代理地址</th>
                    <th className="px-4 py-2.5 text-left">地区</th>
                    <th className="px-4 py-2.5 text-left">成功/失败</th>
                    <th className="px-4 py-2.5 text-left">状态</th>
                    <th className="px-4 py-2.5 text-right">操作</th>
                  </tr>
                </thead>
                <tbody>
                  {pageItems.length === 0 && (
                    <tr>
                      <td colSpan={5} className="px-4 py-8">
                        <div className="empty-state-panel">当前代理池为空，可以先从左侧输入一个或批量导入。</div>
                      </td>
                    </tr>
                  )}
                  {pageItems.map(p => (
                    <tr key={p.id} className="border-b border-[var(--border)]/40 hover:bg-[var(--bg-hover)]/70">
                      <td className="min-w-0 px-4 py-2.5 font-mono text-xs text-[var(--text-secondary)]">
                        <div className="truncate" title={p.url}>{p.url}</div>
                      </td>
                      <td className="px-4 py-2.5 text-[var(--text-muted)]">{p.region || '-'}</td>
                      <td className="px-4 py-2.5">
                        <span className="text-emerald-400">{p.success_count}</span>
                        <span className="text-[var(--text-muted)]"> / </span>
                        <span className="text-red-400">{p.fail_count}</span>
                      </td>
                      <td className="px-4 py-2.5">
                        <Badge variant={p.is_active ? 'success' : 'danger'}>
                          {p.is_active ? '活跃' : '禁用'}
                        </Badge>
                      </td>
                      <td className="px-4 py-2.5">
                        <div className="flex items-center justify-end gap-2">
                          <button onClick={() => toggle(p.id)} className="table-action-btn">
                            {p.is_active ? <ToggleRight className="mr-1.5 h-4 w-4" /> : <ToggleLeft className="mr-1.5 h-4 w-4" />}
                            {p.is_active ? '停用' : '启用'}
                          </button>
                          <button onClick={() => del(p.id)} className="table-action-btn table-action-btn-danger">
                            <Trash2 className="mr-1.5 h-4 w-4" />
                            删除
                          </button>
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <div className="flex shrink-0 flex-col gap-2 border-t border-[var(--border)] px-4 py-2.5 text-xs text-[var(--text-muted)] sm:flex-row sm:items-center sm:justify-between">
              <span>
                显示 {pageStart}-{pageEnd} / {total}
              </span>
              <div className="flex max-w-full flex-wrap items-center justify-end gap-2">
                <select
                  aria-label="每页代理数"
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
                <div className="flex items-center gap-1">
                  <Button
                    size="sm"
                    variant="ghost"
                    className="h-7 w-7 p-0"
                    disabled={safePage <= 1}
                    onClick={() => setPage(value => Math.max(1, value - 1))}
                  >
                    <ChevronLeft className="h-3.5 w-3.5" />
                  </Button>
                  <div className="flex items-center gap-1 text-[var(--text-secondary)]">
                    <input
                      aria-label="跳转到页码"
                      value={pageInput}
                      disabled={pageCount <= 1}
                      onChange={event => setPageInput(event.target.value.replace(/[^0-9]/g, ''))}
                      onBlur={() => {
                        const nextPage = clampAccountPage(Number(pageInput || safePage), total, pageSize)
                        setPage(nextPage)
                        setPageInput(String(nextPage))
                      }}
                      onKeyDown={event => {
                        if (event.key !== 'Enter') return
                        const nextPage = clampAccountPage(Number(pageInput || safePage), total, pageSize)
                        setPage(nextPage)
                        setPageInput(String(nextPage))
                        ;(event.target as HTMLInputElement).blur()
                      }}
                      className="h-7 w-12 rounded-md border border-[var(--border)] bg-transparent px-1 text-center text-xs text-[var(--text-secondary)] transition-colors focus:border-[var(--text-primary)] focus:outline-none focus:ring-1 focus:ring-[var(--text-primary)]"
                    />
                    <span className="min-w-8 text-center">/ {pageCount}</span>
                  </div>
                  <Button
                    size="sm"
                    variant="ghost"
                    className="h-7 w-7 p-0"
                    disabled={safePage >= pageCount}
                    onClick={() => setPage(value => Math.min(pageCount, value + 1))}
                  >
                    <ChevronRight className="h-3.5 w-3.5" />
                  </Button>
                </div>
              </div>
            </div>
          </div>
        </Card>
      </div>
    </div>
  )
}
