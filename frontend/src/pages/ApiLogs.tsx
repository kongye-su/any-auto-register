import { useEffect, useState, type FormEvent } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import * as Dialog from '@radix-ui/react-dialog'
import { ChevronLeft, ChevronRight, RefreshCw, RotateCcw, Trash2, X } from 'lucide-react'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card } from '@/components/ui/card'
import {
  PROVIDER_TYPES, SESSION_STATUSES, SESSION_TYPES, buildQuery, logQueries, logsPath, pageBounds,
  providerError, workbenchPath, type ApiKeyItem, type CallLogItem, type ProviderPage, type ProviderStats, type SessionItem,
} from '@/lib/provider-api'
import { apiFetch, cn } from '@/lib/utils'

const control = 'control-surface control-surface-compact max-w-40'
const logColumns = ['时间', 'API 密钥', '请求', '类型 / Provider', '操作', '状态码', '耗时', 'Request ID', 'Session ID']
const sessionColumns = ['会话 ID', 'API 密钥', '类型 / Provider', '资源值', '外部 ID', '状态', '结果摘要', '创建时间 / 过期时间', '操作']

function useProviderData<T>(path: string, revision: number) {
  const [result, setResult] = useState<{ path: string; revision: number; data?: T; error?: string }>()
  useEffect(() => {
    const controller = new AbortController()
    const { signal } = controller
    apiFetch(path, { signal })
      .then(data => { if (!signal.aborted) setResult({ path, revision, data }) })
      .catch(err => { if (!signal.aborted) setResult({ path, revision, error: providerError(err) }) })
    return () => controller.abort()
  }, [path, revision])
  if (result?.path === path && result.revision === revision) return result
  return { data: undefined, error: undefined }
}

function Stats({ stats }: { stats?: ProviderStats }) {
  const rate = stats?.total_calls ? stats.success_calls / stats.total_calls : 0
  const cards = [
    ['总调用', stats?.total_calls.toLocaleString()],
    ['成功率', stats && rate.toLocaleString('zh-CN', { style: 'percent', maximumFractionDigits: 2 })],
    ['平均耗时 (ms)', stats?.avg_latency_ms.toLocaleString()],
    ['活跃会话', stats?.active_sessions.toLocaleString()],
  ]
  return (
    <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
      {cards.map(([label, value]) => (
        <Card key={label}>
          <div className="text-xs text-[var(--text-secondary)]">{label}</div>
          <div className="mt-1 text-2xl font-semibold tabular-nums">{value ?? '—'}</div>
        </Card>
      ))}
    </div>
  )
}

function LogDetail({ item, close }: { item: CallLogItem; close: () => void }) {
  const fields = [
    ['Request ID', item.request_id], ['Session ID', item.session_id], ['API 密钥', item.api_key_name],
    ['请求方法', item.method], ['路径', item.path], ['状态码', item.status_code], ['耗时', item.latency_ms + ' ms'],
    ['客户端 IP', item.client_ip], ['错误', item.error],
  ]
  return (
    <Dialog.Root open onOpenChange={open => { if (!open) close() }}>
      <Dialog.Portal>
        <Dialog.Overlay className="dialog-backdrop" />
        <Dialog.Content aria-describedby={undefined} className="fixed inset-y-0 right-0 z-50 w-full max-w-xl overflow-y-auto border-l border-[var(--border)] bg-[var(--bg-card)] p-6 shadow-xl">
          <div className="mb-6 flex items-center justify-between">
            <Dialog.Title className="text-lg font-semibold">调用详情</Dialog.Title>
            <Dialog.Close asChild><Button size="icon" variant="ghost" aria-label="关闭"><X size={18} /></Button></Dialog.Close>
          </div>
          <dl className="grid grid-cols-[auto_1fr] gap-x-5 gap-y-3 text-sm">
            {fields.map(([label, value]) => (
              <div key={label} className="contents">
                <dt className="text-[var(--text-secondary)]">{label}</dt>
                <dd className="whitespace-pre-wrap break-all font-mono">{value || '—'}</dd>
              </div>
            ))}
          </dl>
          {(['request_summary', 'response_summary'] as const).map(field => (
            <section key={field} className="mt-6">
              <h3 className="mb-2 text-sm font-medium">{field === 'request_summary' ? '请求摘要' : '响应摘要'}</h3>
              <pre className="whitespace-pre-wrap break-all rounded-lg border border-[var(--border)] bg-[var(--bg-surface)] p-4 text-xs leading-5">{JSON.stringify(item[field], null, 2)}</pre>
            </section>
          ))}
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  )
}

function Cleanup({ onDeleted }: { onDeleted: (deleted: number) => void }) {
  const [open, setOpen] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  async function clean(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (busy) return
    const before_days = Number(new FormData(event.currentTarget).get('before_days'))
    if (!Number.isSafeInteger(before_days) || before_days < 1) {
      setError('保留天数必须为正整数')
      return
    }
    setBusy(true)
    try {
      const response = await apiFetch('/provider-api/logs' + buildQuery({ before_days }), { method: 'DELETE' })
      setOpen(false)
      onDeleted(response.deleted)
    } catch (err) {
      setError(providerError(err))
    } finally {
      setBusy(false)
    }
  }

  return (
    <Dialog.Root open={open} onOpenChange={value => {
      if (busy) return
      setError('')
      setOpen(value)
    }}>
      <Dialog.Trigger asChild>
        <Button size="sm" variant="ghost" className="text-red-500"><Trash2 size={14} className="mr-1.5" />清理旧日志</Button>
      </Dialog.Trigger>
      <Dialog.Portal>
        <Dialog.Overlay className="dialog-backdrop" />
        <Dialog.Content className="fixed inset-0 z-50 m-auto h-fit max-h-[90dvh] w-[min(440px,92vw)] overflow-auto rounded-xl border border-[var(--border)] bg-[var(--bg-card)] p-6">
          <Dialog.Title className="text-lg font-semibold">清理旧日志</Dialog.Title>
          <Dialog.Description className="my-4 text-sm text-[var(--text-secondary)]">将永久删除所有密钥在保留期限之前的调用日志，当前筛选条件不适用。</Dialog.Description>
          <form onSubmit={clean} className="space-y-4 text-sm">
            <label className="block">保留天数
              <input type="number" name="before_days" required min="1" step="1" defaultValue="30" className="control-surface mt-2" />
            </label>
            {error && <p role="alert" className="text-red-500">{error}</p>}
            <div className="flex justify-end gap-2">
              <Dialog.Close asChild><Button type="button" variant="outline" disabled={busy}>取消</Button></Dialog.Close>
              <Button type="submit" variant="destructive" disabled={busy}>确认清理</Button>
            </div>
          </form>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  )
}

function SessionRow({ item }: { item: SessionItem }) {
  const summary = JSON.stringify(item.result)
  return (
    <tr>
      <td className="font-mono">{item.id}</td>
      <td>{item.api_key_name || '—'}</td>
      <td>{item.provider_type}<div className="text-[var(--text-muted)]">{item.provider_key}</div></td>
      <td>{item.resource_value}</td>
      <td>{item.external_id || '—'}</td>
      <td><Badge variant={item.status === 'active' ? 'success' : 'secondary'}>{item.status}</Badge></td>
      <td><div className="max-w-48 truncate font-mono" title={summary}>{summary}</div></td>
      <td>{new Date(item.created_at).toLocaleString('zh-CN')}<div className="text-[var(--text-muted)]">{new Date(item.expires_at).toLocaleString('zh-CN')}</div></td>
      <td>
        <div className="flex gap-1.5">
          <Link className="table-action-btn" to={logsPath({ session_id: item.id })}>关联日志</Link>
          <Link className="table-action-btn" to={workbenchPath(item.id)}>继续使用</Link>
        </div>
      </td>
    </tr>
  )
}

function LogRow({ item, inspect }: { item: CallLogItem; inspect: () => void }) {
  return (
    <tr className="cursor-pointer" onClick={inspect}>
      <td>{new Date(item.created_at).toLocaleString('zh-CN')}</td>
      <td>{item.api_key_name || '—'}</td>
      <td><button className="font-mono text-[var(--text-accent)] hover:underline" title="查看详情">{item.method} {item.path}</button></td>
      <td>{item.provider_type || '—'}<div className="text-[var(--text-muted)]">{item.provider_key}</div></td>
      <td>{item.action || '—'}</td>
      <td><Badge variant={item.status_code >= 400 ? 'danger' : 'success'}>{item.status_code}</Badge></td>
      <td>{item.latency_ms} ms</td>
      <td className="font-mono">{item.request_id}</td>
      <td className="font-mono">{item.session_id || '—'}</td>
    </tr>
  )
}

export default function ApiLogs() {
  const [params, setParams] = useSearchParams()
  const [revision, setRevision] = useState(0)
  const [notice, setNotice] = useState('')
  const [detail, setDetail] = useState<CallLogItem | null>(null)
  const { sessions, list, days, stats } = logQueries(params)
  const keys = useProviderData<{ items: ApiKeyItem[] }>('/api-keys', revision)
  const metrics = useProviderData<ProviderStats>(stats, revision)
  const { data, error } = useProviderData<ProviderPage<SessionItem | CallLogItem>>(list, revision)
  const bounds = data && pageBounds(data.page, data.total, data.page_size)
  const columns = sessions ? sessionColumns : logColumns
  const apiKeyId = params.get('api_key_id') || ''
  const loading = !data && !error

  function update(name: string, value: string) {
    const next = new URLSearchParams(params)
    if (name !== 'page') next.delete('page')
    if (value) next.set(name, value)
    else next.delete(name)
    setParams(next, { replace: true })
  }

  useEffect(() => {
    if (!data || !bounds || data.page === bounds.current) return
    const next = new URLSearchParams(params)
    next.set('page', String(bounds.current))
    setParams(next, { replace: true })
  }, [bounds, data, params, setParams])

  return (
    <div className="space-y-4">
      <div className="toolbar-strip justify-between">
        <h1 className="text-lg font-semibold tracking-tight">API 日志</h1>
        <div className="toolbar-strip">
          <Button size="sm" variant="outline" disabled={loading} onClick={() => setRevision(value => value + 1)}>
            <RefreshCw size={14} className={cn('mr-1.5', loading && 'animate-spin')} />刷新
          </Button>
          {!sessions && <Cleanup onDeleted={count => {
            setNotice('已删除 ' + count + ' 条旧日志')
            update('page', '')
            setRevision(value => value + 1)
          }} />}
        </div>
      </div>
      <Stats stats={metrics.data} />
      {notice && <p role="status" className="text-sm text-emerald-500">{notice}</p>}
      {(error || metrics.error || keys.error) && <p role="alert" className="text-sm text-red-500">{error || metrics.error || keys.error}</p>}
      <Card className="p-0">
        <nav className="flex gap-6 border-b border-[var(--border)] px-4" aria-label="日志类型">
          {['调用日志', '服务会话'].map((label, index) => {
            const active = sessions === (index === 1)
            const to = '/logs' + buildQuery({ tab: index ? 'sessions' : '', api_key_id: apiKeyId })
            return (
              <Link key={label} to={active ? { search: params.toString() } : to} aria-current={active ? 'page' : undefined}
                className={cn('border-b-2 py-3 text-sm font-medium', active ? 'border-[var(--accent)] text-[var(--text-accent)]' : 'border-transparent text-[var(--text-secondary)]')}>
                {label}
              </Link>
            )
          })}
        </nav>
        <div className="toolbar-strip p-4">
          <select aria-label="API 密钥" className={control} value={apiKeyId} onChange={e => update('api_key_id', e.target.value)}>
            <option value="">全部密钥</option>
            {apiKeyId && !keys.data?.items.some(key => String(key.id) === apiKeyId) && <option value={apiKeyId}>#{apiKeyId}</option>}
            {keys.data?.items.map(key => <option key={key.id} value={key.id}>{key.name} · {key.key_preview}</option>)}
          </select>
          <select aria-label="Provider 域" className={control} value={params.get('provider_type') || ''} onChange={e => update('provider_type', e.target.value)}>
            <option value="">全部 Provider</option>
            {(sessions ? SESSION_TYPES : PROVIDER_TYPES).map(type => <option key={type}>{type}</option>)}
          </select>
          {sessions ? (
            <select aria-label="会话状态" className={control} value={params.get('status') || ''} onChange={e => update('status', e.target.value)}>
              <option value="">全部状态</option>
              {SESSION_STATUSES.map(status => <option key={status}>{status}</option>)}
            </select>
          ) : (
            <>
              <select aria-label="状态码分组" className={control} value={params.get('status_group') || ''} onChange={e => update('status_group', e.target.value)}>
                <option value="">全部状态码</option>
                {['2xx', '4xx', '5xx'].map(status => <option key={status}>{status}</option>)}
              </select>
              <select aria-label="时间范围" className={control} value={days} onChange={e => update('days', e.target.value)}>
                {[1, 7, 30, 90].map(value => <option key={value} value={value}>近 {value} 天</option>)}
              </select>
              <input type="search" aria-label="Request ID" placeholder="Request ID" className={control} value={params.get('request_id') || ''} onChange={e => update('request_id', e.target.value)} />
              <input type="search" aria-label="Session ID" placeholder="Session ID" className={control} value={params.get('session_id') || ''} onChange={e => update('session_id', e.target.value)} />
            </>
          )}
          <Button variant="ghost" size="sm" onClick={() => setParams(sessions ? { tab: 'sessions' } : {})}><RotateCcw size={14} className="mr-1.5" />重置</Button>
        </div>
      </Card>
      <Card className="overflow-hidden p-0">
        <div className="glass-table-wrap">
          <table aria-label={sessions ? '服务会话' : '调用日志'} aria-busy={loading} className="w-full whitespace-nowrap text-left text-xs [&_th]:px-3 [&_th]:py-2.5 [&_td]:px-3 [&_td]:py-3">
            <thead className="bg-[var(--bg-pane)] text-[var(--text-muted)]"><tr>{columns.map(name => <th key={name}>{name}</th>)}</tr></thead>
            <tbody className="[&_tr]:border-t [&_tr]:border-[var(--border)] [&_tr:hover]:bg-[var(--bg-hover)]">
              {data?.items.map(item => 'request_id' in item
                ? <LogRow key={item.id} item={item} inspect={() => setDetail(item)} />
                : <SessionRow key={item.id} item={item} />)}
            </tbody>
          </table>
        </div>
        {!data?.items.length && !error && <p className="p-8 text-center text-sm text-[var(--text-muted)]">{loading ? '加载中…' : '暂无记录'}</p>}
        {data && bounds && (
          <div className="toolbar-strip justify-between border-t border-[var(--border)] px-4 py-2 text-xs text-[var(--text-secondary)]">
            <span>显示 {bounds.start}-{bounds.end} / {data.total}</span>
            <div className="flex items-center gap-2">
              <Button variant="ghost" size="sm" aria-label="上一页" disabled={bounds.current <= 1} onClick={() => update('page', String(bounds.current - 1))}><ChevronLeft size={15} /></Button>
              {bounds.current} / {bounds.count}
              <Button variant="ghost" size="sm" aria-label="下一页" disabled={bounds.current >= bounds.count} onClick={() => update('page', String(bounds.current + 1))}><ChevronRight size={15} /></Button>
            </div>
          </div>
        )}
      </Card>
      {detail && <LogDetail item={detail} close={() => setDetail(null)} />}
    </div>
  )
}
