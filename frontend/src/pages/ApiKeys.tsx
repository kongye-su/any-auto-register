import { useEffect, useState, type FormEvent } from 'react'
import { Link } from 'react-router-dom'
import * as Dialog from '@radix-ui/react-dialog'
import { Check, Copy, Eye, EyeOff, Plus, RefreshCw, ShieldCheck, Trash2 } from 'lucide-react'
import { Badge, type BadgeProps } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card } from '@/components/ui/card'
import { isoToLocalDateTimeInputValue } from '@/lib/account-list'
import {
  KEY_SCOPES, buildKeyPayload, buildQuery, keyStatus, logsPath, providerError, toggleScope,
  type ApiKeyItem, type KeyForm,
} from '@/lib/provider-api'
import { apiFetch, cn } from '@/lib/utils'

const scopeColors: Record<string, BadgeProps['variant']> = {
  mailbox: 'default', sms: 'success', captcha: 'warning', proxy: 'secondary', vision: 'danger', '*': 'default',
}
const endpoint = window.location.origin + '/v1'

function CopyButton({ value, label }: { value: string; label: string }) {
  const [feedback, setFeedback] = useState('')
  useEffect(() => {
    if (!feedback) return
    const timer = setTimeout(() => setFeedback(''), 2000)
    return () => clearTimeout(timer)
  }, [feedback])

  async function copy() {
    try {
      await navigator.clipboard.writeText(value)
      setFeedback('已复制')
    } catch {
      setFeedback('复制失败')
    }
  }

  return (
    <Button variant="ghost" size="sm" className="h-7 px-1.5" onClick={copy} title={label} aria-label={label}>
      {feedback === '已复制' ? <Check size={14} className="text-emerald-500" /> : <Copy size={14} />}
      <span aria-live="polite" className={feedback === '复制失败' ? 'text-red-500' : 'sr-only'}>{feedback}</span>
    </Button>
  )
}

function KeySecret({ item }: { item: ApiKeyItem }) {
  const [visible, setVisible] = useState(false)
  const label = visible ? '隐藏密钥' : '显示密钥'
  return (
    <div className="flex items-center gap-1">
      <code className="max-w-48 select-all break-all">{visible ? item.api_key : item.key_preview}</code>
      <Button variant="ghost" size="sm" className="h-7 px-1.5" onClick={() => setVisible(!visible)} title={label} aria-label={label}>
        {visible ? <EyeOff size={14} /> : <Eye size={14} />}
      </Button>
      <CopyButton label="复制完整密钥" value={item.api_key} />
    </div>
  )
}

type KeyAction = { mode: 'create'; item?: undefined } | { mode: 'edit' | 'delete'; item: ApiKeyItem }

function KeyDialog({ action, close, saved }: { action: KeyAction; close: () => void; saved: () => void }) {
  const { item, mode } = action
  const deleting = mode === 'delete'
  const [form, setForm] = useState<KeyForm>({
    name: item?.name ?? '',
    scopes: item?.scopes ?? [],
    whitelist: item?.ip_whitelist.join('\n') ?? '',
    expiration: item?.expires_at ? 'custom' : 'never',
    customDate: isoToLocalDateTimeInputValue(item?.expires_at),
  })
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  async function submit(event: FormEvent) {
    event.preventDefault()
    if (busy) return
    setBusy(true)
    setError('')
    try {
      await apiFetch(item ? '/api-keys/' + item.id : '/api-keys', {
        method: deleting ? 'DELETE' : item ? 'PATCH' : 'POST',
        body: deleting ? undefined : JSON.stringify(buildKeyPayload(form, item)),
      })
      saved()
    } catch (err) {
      setError(providerError(err))
      setBusy(false)
    }
  }

  return (
    <Dialog.Root open onOpenChange={open => { if (!open && !busy) close() }}>
      <Dialog.Portal>
        <Dialog.Overlay className="dialog-backdrop" />
        <Dialog.Content aria-describedby={undefined} className="fixed inset-0 z-50 m-auto h-fit max-h-[90dvh] w-[min(520px,92vw)] overflow-auto rounded-xl border border-[var(--border)] bg-[var(--bg-card)] p-6">
          <Dialog.Title className="mb-5 text-lg font-semibold">{deleting ? '删除' : item ? '编辑' : '新建'} API 密钥</Dialog.Title>
          <form className="space-y-4 text-sm" onSubmit={submit}>
            {deleting ? (
              <p className="break-all">确认删除「{item.name}」？使用此密钥的请求将失效，此操作无法撤销。</p>
            ) : (
              <>
                <label className="block">名称
                  <input required className="control-surface mt-2" value={form.name} onChange={e => setForm({ ...form, name: e.target.value })} />
                </label>
                <fieldset>
                  <legend className="mb-2">权限范围</legend>
                  <div className="grid grid-cols-3 gap-2">
                    {KEY_SCOPES.map(scope => (
                      <label key={scope} className="flex items-center gap-2 rounded-lg border border-[var(--border)] px-2 py-2 text-xs">
                        <input type="checkbox" className="checkbox-accent" checked={form.scopes.includes(scope)}
                          onChange={() => setForm({ ...form, scopes: toggleScope(form.scopes, scope) })} />
                        {scope === '*' ? '* 全部权限' : scope}
                      </label>
                    ))}
                  </div>
                </fieldset>
                <label className="block">过期时间
                  <select className="control-surface mt-2" value={form.expiration} onChange={e => {
                    const value = e.target.value
                    setForm({ ...form, expiration: value === 'never' || value === 'custom' ? value : Number(value) })
                  }}>
                    <option value="never">永不过期</option>
                    {[7, 30, 90].map(days => <option key={days} value={days}>{days} 天后</option>)}
                    <option value="custom">自定义日期</option>
                  </select>
                </label>
                {form.expiration === 'custom' && (
                  <input type="datetime-local" aria-label="自定义过期时间" required step="1" className="control-surface"
                    value={form.customDate} onChange={e => setForm({ ...form, customDate: e.target.value })} />
                )}
                <label className="block">IP 白名单
                  <textarea className="control-surface control-surface-mono mt-2" rows={3} value={form.whitelist}
                    placeholder="IP 或 CIDR，每行一条或用逗号分隔，留空允许所有 IP" onChange={e => setForm({ ...form, whitelist: e.target.value })} />
                </label>
              </>
            )}
            {error && <p role="alert" className="break-all text-red-500">{error}</p>}
            <div className="flex justify-end gap-2">
              <Button type="button" variant="outline" disabled={busy} onClick={close}>取消</Button>
              <Button type="submit" variant={deleting ? 'destructive' : 'default'} disabled={busy}>{deleting ? '确认删除' : '保存'}</Button>
            </div>
          </form>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  )
}

export default function ApiKeys() {
  const [search, setSearch] = useState('')
  const [status, setStatus] = useState('')
  const [scope, setScope] = useState('')
  const [action, setAction] = useState<KeyAction | null>(null)
  const [items, setItems] = useState<ApiKeyItem[]>([])
  const [loading, setLoading] = useState(true)
  const [updating, setUpdating] = useState(false)
  const [error, setError] = useState('')
  const [revision, setRevision] = useState(0)
  const query = buildQuery({ search, status, scope })
  const refresh = () => setRevision(value => value + 1)

  useEffect(() => {
    const controller = new AbortController()
    const { signal } = controller
    setLoading(true)
    setError('')
    apiFetch('/api-keys' + query, { signal })
      .then(data => { if (!signal.aborted) setItems(data.items) })
      .catch(err => {
        if (signal.aborted) return
        setItems([])
        setError(providerError(err))
      })
      .finally(() => { if (!signal.aborted) setLoading(false) })
    return () => controller.abort()
  }, [query, revision])

  async function toggle(item: ApiKeyItem) {
    setUpdating(true)
    try {
      await apiFetch('/api-keys/' + item.id, { method: 'PATCH', body: JSON.stringify({ enabled: !item.enabled }) })
      refresh()
    } catch (err) {
      setError(providerError(err))
    } finally {
      setUpdating(false)
    }
  }

  return (
    <div className="space-y-4">
      <Card className="bg-[var(--bg-pane)]/40 p-0">
        <div className="toolbar-strip border-b border-[var(--border)] px-5 py-4">
          <h1 className="mr-3 text-lg font-semibold tracking-tight">API 密钥</h1>
          <div className="flex min-w-0 items-center gap-2 rounded-lg border border-[var(--border)] bg-[var(--bg-surface)] px-2 text-xs">
            <code className="truncate">{endpoint}</code><CopyButton label="复制接口基址" value={endpoint} />
          </div>
          <Button size="sm" variant="outline" className="ml-auto" onClick={refresh} disabled={loading}>
            <RefreshCw size={14} className={cn('mr-1.5', loading && 'animate-spin')} />刷新
          </Button>
          <Button size="sm" onClick={() => setAction({ mode: 'create' })}><Plus size={15} className="mr-1" />新建 API Key</Button>
        </div>
        <div className="toolbar-strip px-5 py-3">
          <input type="search" className="control-surface control-surface-compact max-w-72" aria-label="搜索密钥" placeholder="搜索名称或密钥预览" value={search} onChange={e => setSearch(e.target.value)} />
          <select className="control-surface control-surface-compact max-w-32" aria-label="状态" value={status} onChange={e => setStatus(e.target.value)}>
            <option value="">全部状态</option><option value="active">启用中</option><option value="disabled">已禁用</option><option value="expired">已过期</option>
          </select>
          <select className="control-surface control-surface-compact max-w-32" aria-label="Scope" value={scope} onChange={e => setScope(e.target.value)}>
            <option value="">全部 Scope</option>
            {KEY_SCOPES.map(value => <option key={value}>{value}</option>)}
          </select>
        </div>
      </Card>
      {error && <p role="alert" className="text-sm text-red-500">{error}</p>}
      <Card className="glass-table-wrap p-0">
        <table aria-label="API 密钥" aria-busy={loading} className="w-full text-left text-xs [&_td]:px-3 [&_td]:py-3 [&_th]:whitespace-nowrap [&_th]:px-3 [&_th]:py-2.5">
          <thead className="bg-[var(--bg-pane)] text-[var(--text-muted)]">
            <tr><th>名称</th><th>密钥</th><th>权限 Scope</th><th>状态</th><th>调用（今日 / 累计）</th><th>最近使用</th><th>过期时间</th><th>操作</th></tr>
          </thead>
          <tbody>
            {items.map(item => (
              <tr key={item.id} className="border-t border-[var(--border)] hover:bg-[var(--bg-hover)]">
                <td>
                  <div className="min-w-20 max-w-48 break-all text-sm font-medium">{item.name}</div>
                  {item.ip_whitelist.length > 0 && (
                    <Badge className="mt-1 gap-1" title={'IP 白名单 ' + item.ip_whitelist.length + ' 条'}>
                      <ShieldCheck size={12} />{item.ip_whitelist.length}
                    </Badge>
                  )}
                </td>
                <td><KeySecret item={item} /></td>
                <td><div className="flex max-w-40 flex-wrap gap-1">{item.scopes.map(value => <Badge variant={scopeColors[value]} key={value}>{value}</Badge>)}</div></td>
                <td>
                  <div className="flex items-center gap-2 whitespace-nowrap">
                    <button role="switch" aria-checked={item.enabled} aria-label={'启用 ' + item.name} disabled={updating || loading}
                      onClick={() => toggle(item)} className={cn('w-8 rounded-full p-0.5 disabled:opacity-50', item.enabled ? 'bg-[var(--accent)]' : 'bg-zinc-500')}>
                      <span className={cn('block size-3.5 rounded-full bg-white transition-transform', item.enabled && 'translate-x-3.5')} />
                    </button>
                    {keyStatus(item) === 'expired' ? <Badge variant="warning">已过期</Badge> : item.enabled ? '启用中' : '已禁用'}
                  </div>
                </td>
                <td className="whitespace-nowrap tabular-nums">{item.today_calls} / {item.total_calls}</td>
                <td>{item.last_used_at ? new Date(item.last_used_at).toLocaleString('zh-CN') : '从未使用'}</td>
                <td>{item.expires_at ? new Date(item.expires_at).toLocaleString('zh-CN') : '永不过期'}</td>
                <td>
                  <div className="flex gap-1.5">
                    <button className="table-action-btn" onClick={() => setAction({ mode: 'edit', item })}>编辑</button>
                    <Link className="table-action-btn" to={logsPath({ api_key_id: item.id })}>查看日志</Link>
                    <button className="table-action-btn table-action-btn-danger" title="删除" aria-label={'删除 ' + item.name} onClick={() => setAction({ mode: 'delete', item })}><Trash2 size={14} /></button>
                  </div>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        {!items.length && !error && <p className="p-8 text-center text-sm text-[var(--text-muted)]">{loading ? '加载中…' : '暂无 API 密钥'}</p>}
      </Card>
      {action && <KeyDialog action={action} close={() => setAction(null)} saved={() => { setAction(null); refresh() }} />}
    </div>
  )
}
