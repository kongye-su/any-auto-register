import { useEffect, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { Copy, History, LoaderCircle, Mail, MessageSquare, RefreshCw, Trash2 } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Card } from '@/components/ui/card'
import {
  SESSION_TYPES, buildQuery, buildWorkbenchPayload, mailboxDirectFields, providerError, workbenchDomain,
  type AccountResourceItem, type ProviderOption, type ProviderPage, type SessionItem, type WorkbenchAction, type WorkbenchDomain,
} from '@/lib/provider-api'
import { apiFetch, cn } from '@/lib/utils'

const domains = { mailbox: '邮箱服务', sms: '接码服务' }
const sources = { session: '已有会话', account: '账号邮箱资源', direct: '外部 ID 直连', create: '新建分配' }
const actions: Record<WorkbenchAction, string> = {
  'mailbox/allocate': '分配新邮箱', 'mailbox/wait-code': '获取验证码', 'mailbox/wait-link': '获取验证链接',
  'sms/rent': '租用新号码', 'sms/wait-code': '获取短信验证码', 'sms/complete': '标记成功', 'sms/cancel': '取消释放',
}
type Source = keyof typeof sources
type Session = Pick<SessionItem, 'id' | 'provider_key' | 'resource_value' | 'external_id' | 'status'>
type Entry = { time: Date; domain: WorkbenchDomain; target: string; action: WorkbenchAction; value: string; failed: boolean }

function CopyValue({ label, value }: { label: string; value: string }) {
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
    <div className="flex min-w-0 items-center gap-1">
      <code className="select-all break-all">{value}</code>
      <Button type="button" variant="ghost" size="sm" className="h-7 shrink-0 px-1.5" onClick={copy} aria-label={'复制' + label}>
        <Copy size={14} /><span aria-live="polite">{feedback}</span>
      </Button>
    </div>
  )
}

function useWorkbenchData<T>(path: string, revision: number) {
  const [result, setResult] = useState<{ path: string; revision: number; data?: T; error?: string }>()
  useEffect(() => {
    const controller = new AbortController()
    const { signal } = controller
    apiFetch(path, { signal })
      .then(data => { if (!signal.aborted) setResult({ path, revision, data }) })
      .catch(err => { if (!signal.aborted) setResult({ path, revision, error: providerError(err) }) })
    return () => controller.abort()
  }, [path, revision])
  if (result?.path !== path) return { loading: true, data: undefined, error: undefined }
  return { ...result, loading: result.revision !== revision }
}

function AccountPicker({ revision }: { revision: number }) {
  const [query, setQuery] = useState('')
  const path = '/provider-workbench/account-resources?' + new URLSearchParams({ q: query.trim(), provider_type: 'mailbox', limit: '30' })
  const { data, error } = useWorkbenchData<{ items: AccountResourceItem[]; total: number }>(path, revision)
  return (
    <div className="space-y-3">
      <input type="search" className="control-surface" aria-label="搜索账号邮箱" placeholder="搜索账号邮箱或标识"
        value={query} onChange={e => setQuery(e.target.value)} />
      {error ? <p role="alert" className="text-red-500">{error}</p> : (
        <label className="block">账号邮箱资源{data && '（共 ' + data.total + ' 条）'}
          <select key={path} name="account_resource_id" className="control-surface mt-2" defaultValue="">
            <option value="">{!data ? '搜索中…' : data.items.length ? '请选择账号邮箱资源' : '暂无匹配资源'}</option>
            {data?.items.map(item => (
              <option key={item.id} value={item.id}>{item.resource_value} · {item.platform} · {item.provider_key} · 账号 #{item.account_id}</option>
            ))}
          </select>
        </label>
      )}
    </div>
  )
}

function SessionPicker({ domain, id, onSelect, created, revision }: {
  domain: WorkbenchDomain; id: string; onSelect: (id: string) => void; created?: Session; revision: number
}) {
  const [initialId] = useState(id)
  const [result, setResult] = useState<{ items?: Session[]; error?: string }>({})
  const { items, error } = result
  useEffect(() => {
    const controller = new AbortController()
    const { signal } = controller
    async function load() {
      const rows: Session[] = []
      // A link from the logs can point past the first page.
      for (let page = 1; !signal.aborted; page++) {
        const query = buildQuery({ provider_type: domain, page, page_size: 50 })
        const data: ProviderPage<SessionItem> = await apiFetch('/provider-api/sessions' + query, { signal })
        rows.push(...data.items)
        if (!initialId || data.items.some(item => item.id === initialId) || !data.items.length || rows.length >= data.total) break
      }
      if (!signal.aborted) setResult({ items: rows })
    }
    load().catch(err => { if (!signal.aborted) setResult({ error: providerError(err) }) })
    return () => controller.abort()
  }, [domain, initialId, revision])

  const sessions = items || []
  const options = created && !sessions.some(item => item.id === created.id) ? [created, ...sessions] : sessions
  const selected = options.find(item => item.id === id)
  const label = domain === 'sms' ? '手机号码' : '邮箱'
  return (
    <div className="space-y-3">
      <label className="block">{label}会话
        <select name="session_id" className="control-surface mt-2" value={selected?.id || ''} onChange={e => onSelect(e.target.value)}>
          <option value="">{!items && !error ? '加载中…' : options.length ? '请选择已有会话' : '暂无会话'}</option>
          {options.map(item => (
            <option key={item.id} value={item.id}>
              {item.resource_value} · {item.provider_key} · {item.status} · {domain === 'sms' ? item.external_id : item.id}
            </option>
          ))}
        </select>
      </label>
      {error && <p role="alert" className="break-all text-red-500">{error}</p>}
      {id && items && !selected && <p role="alert" className="break-all text-red-500">未找到会话 {id}</p>}
      {selected && (
        <dl className="grid grid-cols-[auto_minmax(0,1fr)] items-center gap-x-4 gap-y-1 rounded-lg border border-[var(--border)] bg-[var(--bg-surface)] p-3 text-xs">
          <dt className="text-[var(--text-muted)]">{label}</dt>
          <dd><CopyValue label={label} value={selected.resource_value} /></dd>
          <dt className="text-[var(--text-muted)]">外部 ID</dt>
          <dd>{selected.external_id ? <CopyValue label="外部 ID" value={selected.external_id} /> : '—'}</dd>
        </dl>
      )}
    </div>
  )
}

function ResultHistory({ entries, clear }: { entries: Entry[]; clear: () => void }) {
  return (
    <Card className="min-w-0 p-0">
      <div className="toolbar-strip justify-between border-b border-[var(--border)] px-4 py-3">
        <h2 className="flex items-center gap-2 font-semibold"><History size={16} />结果记录</h2>
        <Button variant="ghost" size="sm" disabled={!entries.length} onClick={clear}><Trash2 size={14} className="mr-1.5" />清空记录</Button>
      </div>
      <ol aria-live="polite" className="max-h-[65vh] divide-y divide-[var(--border)] overflow-y-auto">
        {entries.map(entry => (
          <li key={entry.time.getTime()} className="space-y-1 px-4 py-3">
            <div className="toolbar-strip text-xs text-[var(--text-secondary)]">
              <span>{domains[entry.domain]} · {actions[entry.action]}</span>
              <time className="ml-auto tabular-nums">{entry.time.toLocaleTimeString('zh-CN')}</time>
            </div>
            <p className="break-all text-xs text-[var(--text-muted)]">{entry.target}</p>
            <div className={entry.failed ? 'text-red-500' : 'text-[var(--text-accent)]'}>
              <CopyValue label="结果" value={entry.value} />
            </div>
          </li>
        ))}
      </ol>
      {!entries.length && <p className="p-8 text-center text-[var(--text-muted)]">暂无操作记录</p>}
    </Card>
  )
}

function Workbench({ initialId }: { initialId: string }) {
  const [domain, setDomain] = useState(workbenchDomain(initialId))
  const [source, setSource] = useState<Source>('session')
  const [sessionIds, setSessionIds] = useState({ mailbox: domain === 'mailbox' ? initialId : '', sms: domain === 'sms' ? initialId : '' })
  const [directProviderKeys, setDirectProviderKeys] = useState<Record<WorkbenchDomain, string>>({ mailbox: '', sms: '' })
  const [created, setCreated] = useState<Partial<Record<WorkbenchDomain, Session>>>({})
  const [revision, setRevision] = useState(0)
  const [busy, setBusy] = useState<WorkbenchAction>()
  const [error, setError] = useState('')
  const [entries, setEntries] = useState<Entry[]>([])
  const providers = useWorkbenchData<Record<WorkbenchDomain, ProviderOption[]>>('/provider-workbench/providers', revision)
  const sms = domain === 'sms'
  const creating = source === 'create'
  const loading = providers.loading
  const directProviderKey = directProviderKeys[domain]
  const selectedDirectProvider = source === 'direct'
    ? providers.data?.[domain].find(item => item.provider_key === directProviderKey)
    : undefined
  const directFields = !sms && selectedDirectProvider ? mailboxDirectFields(selectedDirectProvider) : undefined
  const selectSession = (id: string) => setSessionIds(previous => ({ ...previous, [domain]: id }))
  const selectDirectProvider = (key: string) => setDirectProviderKeys(previous => ({ ...previous, [domain]: key }))
  const refresh = () => setRevision(value => value + 1)

  async function run(action: WorkbenchAction, form: FormData) {
    if (busy) return
    setError('')
    let body: string
    try {
      body = JSON.stringify(buildWorkbenchPayload(action, form, directFields))
    } catch (err) {
      setError(providerError(err))
      return
    }
    setBusy(action)
    let target = String(form.get('session_id') || form.get('email') || form.get('external_id') || form.get('provider_key') || '默认策略')
    if (source === 'account') target = '账号邮箱资源 #' + form.get('account_resource_id')
    function record(value: string, failed = false) {
      const entry = { time: new Date(), domain, action, target, value, failed }
      setEntries(previous => [entry, ...previous])
    }
    try {
      const result = await apiFetch('/provider-workbench/' + action, { method: 'POST', body })
      if (creating) {
        const resource = sms ? result.phone_number : result.email
        const session = {
          id: result.session_id, provider_key: result.provider_key, external_id: result.external_id, resource_value: resource, status: 'active',
        }
        setCreated(previous => ({ ...previous, [domain]: session }))
        selectSession(session.id)
        setSource('session')
        target = result.provider_key + ' · ' + result.session_id
        record(resource)
      } else if (action === 'sms/complete' || action === 'sms/cancel') {
        record(result.ok ? '成功' : '失败', !result.ok)
        refresh()
      } else {
        target = result.email || result.external_id || target
        record(action === 'mailbox/wait-link' ? result.link : result.code)
      }
    } catch (err) {
      const message = providerError(err)
      setError(message)
      record(message, true)
    } finally {
      setBusy(undefined)
    }
  }

  function actionButton(action: WorkbenchAction, secondary = false) {
    return (
      <Button type="button" variant={secondary ? 'outline' : 'default'} disabled={!!busy}
        className={action === 'sms/cancel' ? 'text-red-500' : undefined}
        onClick={e => run(action, new FormData(e.currentTarget.form!))}>
        {busy === action && <LoaderCircle className="mr-2 animate-spin" size={15} />}{actions[action]}
      </Button>
    )
  }

  return (
    <div className="space-y-4 text-sm">
      <div className="toolbar-strip justify-between">
        <div>
          <h1 className="text-lg font-semibold tracking-tight">服务工作台</h1>
          <p className="mt-1 text-xs text-[var(--text-secondary)]">通过管理端直接使用邮箱和接码服务，无需 API Key。</p>
        </div>
        <Button size="sm" variant="outline" onClick={refresh} disabled={loading || !!busy}>
          <RefreshCw size={14} className={cn('mr-1.5', loading && 'animate-spin')} />刷新
        </Button>
      </div>
      <div className="grid items-start gap-4 xl:grid-cols-[minmax(0,3fr)_minmax(0,2fr)]">
        <Card className="min-w-0 p-0">
          <div className="flex gap-6 border-b border-[var(--border)] px-5" role="group" aria-label="服务类型">
            {SESSION_TYPES.map(type => {
              const Icon = type === 'mailbox' ? Mail : MessageSquare
              return (
                <button key={type} aria-pressed={domain === type} disabled={!!busy} onClick={() => {
                  if (domain === type) return
                  setDomain(type)
                  setSource('session')
                  setError('')
                }} className={cn('flex items-center gap-2 border-b-2 py-3 font-medium', domain === type
                  ? 'border-[var(--accent)] text-[var(--text-accent)]' : 'border-transparent text-[var(--text-secondary)]')}>
                  <Icon size={16} />{domains[type]}
                </button>
              )
            })}
          </div>
          <form key={domain} onSubmit={e => e.preventDefault()} onChange={() => setError('')}>
            <fieldset className="min-w-0 space-y-4 p-5" disabled={!!busy}>
              <div className="toolbar-strip" role="group" aria-label="目标来源">
                {(Object.keys(sources) as Source[]).map(mode => sms && mode === 'account' ? null : (
                  <Button key={mode} type="button" size="sm" variant="ghost" aria-pressed={source === mode}
                    className={source === mode ? 'bg-[var(--accent-soft)] text-[var(--text-accent)]' : undefined}
                    onClick={() => { setSource(mode); setError('') }}>
                    {mode === 'create' && sms ? '新建租号' : sources[mode]}
                  </Button>
                ))}
              </div>
              {!creating && (
                <fieldset hidden={source !== 'session'} disabled={source !== 'session'} className="min-w-0">
                  <SessionPicker domain={domain} revision={revision} created={created[domain]}
                    id={sessionIds[domain]} onSelect={selectSession} />
                </fieldset>
              )}
              {source === 'account' && <AccountPicker revision={revision} />}
              {(creating || source === 'direct') && (
                <div key={source} className="space-y-4">
                  <label className="block">服务商
                    <select
                      name="provider_key"
                      value={creating ? undefined : (selectedDirectProvider?.provider_key || '')}
                      defaultValue={creating ? '' : undefined}
                      onChange={creating ? undefined : e => selectDirectProvider(e.target.value)}
                      className="control-surface mt-2"
                    >
                      <option value="">{creating ? '默认策略' : '请选择服务商'}</option>
                      {providers.data?.[domain].map(item => (
                        <option key={item.provider_key} value={item.provider_key} title={item.description}>
                          {item.label} · {item.provider_key}{item.is_default ? '（默认）' : ''}
                        </option>
                      ))}
                    </select>
                  </label>
                  {providers.error && <p role="alert" className="break-all text-red-500">{providers.error}</p>}
                  {creating && sms && (
                    <div className="grid gap-4 sm:grid-cols-2">
                      <label>服务标识（必填）<input name="service" required className="control-surface mt-2" /></label>
                      <label>国家或地区（可选）<input name="country" className="control-surface mt-2" /></label>
                    </div>
                  )}
                  {!creating && sms && (
                    <label className="block">外部 ID（activation_id）
                      <input name="external_id" className="control-surface mt-2" />
                    </label>
                  )}
                  {!creating && !sms && (
                    selectedDirectProvider && directFields ? (
                      <div key={selectedDirectProvider.provider_key} className="space-y-4">
                        {directFields.includes('email') && (
                          <label className="block">邮箱<input name="email" className="control-surface mt-2" /></label>
                        )}
                        {directFields.includes('external_id') && (
                          <label className="block">
                            外部 ID{selectedDirectProvider.external_id_label && `（${selectedDirectProvider.external_id_label}）`}
                            <input name="external_id" className="control-surface mt-2" />
                          </label>
                        )}
                      </div>
                    ) : (
                      <p className="text-xs text-[var(--text-muted)]">请先选择服务商，将根据服务商自动显示所需字段。</p>
                    )
                  )}
                </div>
              )}
              {creating ? actionButton(sms ? 'sms/rent' : 'mailbox/allocate') : (
                <div className="space-y-4 border-t border-[var(--border)] pt-4">
                  <div className="grid gap-4 sm:grid-cols-2">
                    {!sms && <label>关键词（可选）<input name="keyword" className="control-surface mt-2" /></label>}
                    <label>超时时间（秒）
                      <input type="number" name="timeout" min={1} max={180} defaultValue={sms ? 120 : 60} className="control-surface mt-2" />
                    </label>
                  </div>
                  {!sms && (
                    <>
                      <label className="block">验证码正则（可选）<input name="code_pattern" className="control-surface mt-2" /></label>
                      <label className="flex items-center gap-2">
                        <input type="checkbox" name="ignore_existing" className="checkbox-accent" defaultChecked />仅等待新邮件
                      </label>
                    </>
                  )}
                  <div className="toolbar-strip">
                    {actionButton(sms ? 'sms/wait-code' : 'mailbox/wait-code')}
                    {sms ? <>{actionButton('sms/complete', true)}{actionButton('sms/cancel', true)}</> : actionButton('mailbox/wait-link', true)}
                  </div>
                </div>
              )}
              {error && <p role="alert" className="break-all text-red-500">{error}</p>}
            </fieldset>
          </form>
        </Card>
        <ResultHistory entries={entries} clear={() => setEntries([])} />
      </div>
    </div>
  )
}

export default function ProviderWorkbench() {
  const [params] = useSearchParams()
  const id = params.get('session_id')?.trim() || ''
  return <Workbench key={id} initialId={id} />
}
