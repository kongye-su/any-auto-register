import { useEffect, useRef, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { Copy, History, LoaderCircle, Mail, MessageSquare, RefreshCw, Trash2 } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Card } from '@/components/ui/card'
import {
  SESSION_TYPES, buildQuery, buildSafeEmailPreview, buildWorkbenchPayload, providerError, workbenchDomain, workbenchRequest,
  type AccountResourceItem, type MailboxMessageDetail, type MailboxMessageListResponse, type ProviderOption,
  type ProviderPage, type SessionItem, type WorkbenchDomain,
} from '@/lib/provider-api'
import { apiFetch, cn } from '@/lib/utils'

const domains = { mailbox: '邮箱服务', sms: '接码服务' }
const sources = { session: '已有会话', account: '账号邮箱资源', direct: '外部 ID 直连', create: '新建分配' }
const actions = {
  'mailbox/accounts': '获取邮箱', 'mailbox/sessions': '绑定直连会话',
  'sms/activations': '租用新号码', 'sms/wait-code': '获取短信验证码', 'sms/complete': '标记成功', 'sms/cancel': '取消释放',
}
type Source = keyof typeof sources
type SubmitAction = keyof typeof actions
type MailboxReadAction = 'mailbox/messages' | 'mailbox/messages/detail'
type Session = Pick<SessionItem, 'id' | 'provider_key' | 'resource_value' | 'external_id' | 'status'>
type Entry = { time: Date; domain: WorkbenchDomain; target: string; action: SubmitAction; value: string; failed: boolean }
const targetFormId = 'workbench-target'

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
        <select name={domain === 'sms' ? 'session_id' : undefined} className="control-surface mt-2"
          value={selected?.id || ''} onChange={e => onSelect(e.target.value)}>
          <option value="">{!items && !error ? '加载中…' : options.length ? '请选择已有会话' : '暂无会话'}</option>
          {options.map(item => (
            <option key={item.id} value={item.id}>
              {item.resource_value} · {item.provider_key} · {item.status} · {domain === 'sms' ? item.external_id : item.id}
            </option>
          ))}
        </select>
      </label>
      {domain === 'mailbox' && (
        <label className="block">会话 ID
          <input name="session_id" className="control-surface mt-2" placeholder="mbx_…" value={id} onChange={e => onSelect(e.target.value)} />
        </label>
      )}
      {error && <p role="alert" className="break-all text-red-500">{error}</p>}
      {domain === 'sms' && id && items && !selected && <p role="alert" className="break-all text-red-500">未找到会话 {id}</p>}
      {selected && (
        <dl className="grid grid-cols-[auto_minmax(0,1fr)] items-center gap-x-4 gap-y-1 rounded-lg border border-[var(--border)] bg-[var(--bg-surface)] p-3 text-xs">
          <dt className="text-[var(--text-muted)]">{label}</dt>
          <dd><CopyValue label={label} value={selected.resource_value} /></dd>
          {domain === 'sms' && <>
            <dt className="text-[var(--text-muted)]">外部 ID</dt>
            <dd>{selected.external_id ? <CopyValue label="外部 ID" value={selected.external_id} /> : '—'}</dd>
          </>}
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

function useMailboxRequest<T>(action: MailboxReadAction) {
  const request = useRef<{ controller?: AbortController; sequence: number }>({ sequence: 0 })
  const [result, setResult] = useState<{ data?: T; loading?: boolean; error?: string }>({})

  useEffect(() => {
    const current = request.current
    return () => current.controller?.abort()
  }, [])

  function reset() {
    request.current.controller?.abort()
    request.current.sequence++
    setResult({})
  }

  async function run(form: FormData, append?: (previous: T, next: T) => T) {
    request.current.controller?.abort()
    const controller = new AbortController()
    const sequence = ++request.current.sequence
    const { signal } = controller
    request.current.controller = controller
    const isCurrent = () => !signal.aborted && request.current.sequence === sequence
    setResult(previous => ({ data: append ? previous.data : undefined, loading: true }))
    try {
      const { path, method } = workbenchRequest(action)
      const body = JSON.stringify(buildWorkbenchPayload(action, form))
      const data: T = await apiFetch(path, { method, body, signal })
      if (isCurrent()) setResult(previous => ({ data: append && previous.data ? append(previous.data, data) : data }))
    } catch (err) {
      if (isCurrent()) setResult(previous => ({ data: previous.data, error: providerError(err) }))
    }
  }

  return { ...result, reset, run }
}

const staticEmailTags = new Set(
  'a abbr b blockquote br caption center code dd del div dl dt em font h1 h2 h3 h4 h5 h6 hr i li ol p pre s small span strong sub sup table tbody td tfoot th thead tr u ul'.split(' '),
)

function sanitizeEmailHtml(html: string) {
  // A template stays inert while the browser parses and filters the email.
  const template = document.createElement('template')
  template.innerHTML = html
  for (const element of template.content.querySelectorAll('*')) {
    if (element.namespaceURI !== 'http://www.w3.org/1999/xhtml' || !staticEmailTags.has(element.localName)) {
      element.remove()
    } else {
      for (const attribute of Array.from(element.attributes)) element.removeAttributeNode(attribute)
    }
  }
  return template.innerHTML
}

function MessageDetail({ message }: { message: MailboxMessageDetail }) {
  const [showText, setShowText] = useState(false)
  return (
    <section className="space-y-3 border-t border-[var(--border)] px-4 py-3" aria-label="邮件详情">
      <h3 className="break-words font-semibold">{message.subject || '（无主题）'}</h3>
      <dl className="grid grid-cols-[auto_minmax(0,1fr)] gap-x-4 gap-y-1 break-words text-xs">
        <dt>发件人</dt><dd>{message.sender || '—'}</dd>
        <dt>收件人</dt><dd>{message.to || '—'}</dd>
        <dt>时间</dt><dd>{message.received_at ? new Date(message.received_at).toLocaleString('zh-CN') : '—'}</dd>
      </dl>
      {!!(message.body_html && message.body_text) && (
        <Button type="button" variant="outline" size="sm" onClick={() => setShowText(value => !value)}>
          {showText ? '查看 HTML' : '查看纯文本'}
        </Button>
      )}
      {message.body_html && !showText ? (
        <iframe title="邮件 HTML 正文" className="h-80 w-full rounded-lg border border-[var(--border)] bg-white"
          {...buildSafeEmailPreview(sanitizeEmailHtml(message.body_html))} />
      ) : <pre className="whitespace-pre-wrap break-words font-sans">{message.body_text || '暂无正文'}</pre>}
    </section>
  )
}

function MailboxInbox({ list, detail, loadMore, readMessage }: {
  list: ReturnType<typeof useMailboxRequest<MailboxMessageListResponse>>
  detail: ReturnType<typeof useMailboxRequest<MailboxMessageDetail>>
  loadMore: (form: FormData, cursor: string) => void
  readMessage: (form: FormData, id: string) => void
}) {
  const page = list.data
  const cursor = page?.has_more ? page.next_cursor : null
  return (
    <Card className="min-w-0 p-0">
      <h2 className="flex items-center gap-2 border-b border-[var(--border)] px-4 py-3 font-semibold"><Mail size={16} />收件箱</h2>
      {list.loading && <p role="status" className="px-4 py-3">{page ? '正在加载更多…' : '正在读取邮件…'}</p>}
      {list.error && <p role="alert" className="break-words px-4 py-3 text-red-500">读取邮件失败：{list.error}</p>}
      {!page && !list.loading && !list.error && <p className="p-8 text-center text-[var(--text-muted)]">选择邮箱后，点击“获取邮件”。</p>}
      {page?.is_complete === false && <p className="px-4 py-3 text-[var(--text-secondary)]">仅显示上游最近窗口内的邮件。</p>}
      {page && !page.items.length && !list.loading && !list.error && <p className="p-8 text-center text-[var(--text-muted)]">暂无邮件</p>}
      <ul className="max-h-[50vh] divide-y divide-[var(--border)] overflow-y-auto">
        {page?.items.map(item => (
          <li key={item.id}>
            <button type="button" form={targetFormId} aria-pressed={detail.data?.id === item.id}
              className="w-full space-y-1 break-words px-4 py-3 text-left hover:bg-[var(--bg-surface)] aria-pressed:bg-[var(--accent-soft)]"
              onClick={e => readMessage(new FormData(e.currentTarget.form!), item.id)}>
              <div className="font-medium">{item.subject || '（无主题）'}</div>
              <div className="toolbar-strip justify-between text-xs text-[var(--text-secondary)]">
                <span>{item.sender || '—'}</span>
                {item.received_at && <time dateTime={item.received_at}>{new Date(item.received_at).toLocaleString('zh-CN')}</time>}
              </div>
              {item.preview && <p className="line-clamp-2 text-xs text-[var(--text-muted)]">{item.preview}</p>}
            </button>
          </li>
        ))}
      </ul>
      {cursor && (
        <div className="px-4 py-3">
          <Button type="button" form={targetFormId} variant="outline" size="sm" disabled={list.loading}
            onClick={e => loadMore(new FormData(e.currentTarget.form!), cursor)}>加载更多</Button>
        </div>
      )}
      {detail.loading && <p role="status" className="border-t border-[var(--border)] px-4 py-3">正在读取邮件详情…</p>}
      {detail.error && <p role="alert" className="break-words px-4 py-3 text-red-500">读取邮件详情失败：{detail.error}</p>}
      {detail.data && <MessageDetail key={detail.data.id} message={detail.data} />}
    </Card>
  )
}

function Workbench({ initialId }: { initialId: string }) {
  const [domain, setDomain] = useState(workbenchDomain(initialId))
  const [source, setSource] = useState<Source>('session')
  const [sessionIds, setSessionIds] = useState({ mailbox: domain === 'mailbox' ? initialId : '', sms: domain === 'sms' ? initialId : '' })
  const [created, setCreated] = useState<Partial<Record<WorkbenchDomain, Session>>>({})
  const [revision, setRevision] = useState(0)
  const [busy, setBusy] = useState<SubmitAction>()
  const [error, setError] = useState('')
  const [entries, setEntries] = useState<Entry[]>([])
  const providers = useWorkbenchData<Record<WorkbenchDomain, ProviderOption[]>>('/provider-workbench/providers', revision)
  const sms = domain === 'sms'
  const creating = source === 'create'
  const loading = providers.loading
  const [directProviderKeys, setDirectProviderKeys] = useState<Record<WorkbenchDomain, string>>({ mailbox: '', sms: '' })
  const directProviderKey = directProviderKeys[domain]
  const selectedDirectProvider = source === 'direct' ? providers.data?.[domain].find(item => item.provider_key === directProviderKey) : undefined
  const directFields = selectedDirectProvider?.direct_fields
  const list = useMailboxRequest<MailboxMessageListResponse>('mailbox/messages')
  const detail = useMailboxRequest<MailboxMessageDetail>('mailbox/messages/detail')
  const selectDirectProvider = (key: string) => setDirectProviderKeys(previous => ({ ...previous, [domain]: key }))
  const selectSession = (id: string) => setSessionIds(previous => ({ ...previous, [domain]: id }))
  const refresh = () => setRevision(value => value + 1)

  function clearTargetResult() {
    setError('')
    if (!sms) {
      list.reset()
      detail.reset()
    }
  }

  function loadMessages(form: FormData, cursor?: string) {
    if (!cursor) {
      detail.reset()
      void list.run(form)
      return
    }
    form.set('cursor', cursor)
    void list.run(form, (previous, next) => ({
      ...next, items: [...previous.items, ...next.items], is_complete: previous.is_complete && next.is_complete,
    }))
  }

  function readMessage(form: FormData, id: string) {
    form.set('message_id', id)
    void detail.run(form)
  }

  async function run(action: SubmitAction, form: FormData) {
    if (busy) return
    clearTargetResult()
    let body: string
    try {
      body = JSON.stringify(buildWorkbenchPayload(action, form, selectedDirectProvider))
    } catch (err) {
      setError(providerError(err))
      return
    }
    setBusy(action)
    let target = String(form.get('session_id') || form.get('external_id') || form.get('provider_key') || '默认策略')
    function record(value: string, failed = false) {
      const entry = { time: new Date(), domain, action, target, value, failed }
      setEntries(previous => [entry, ...previous])
    }
    try {
      const request = workbenchRequest(action)
      const result = await apiFetch(request.path, { method: request.method, body })
      if (creating || action === 'mailbox/sessions') {
        const resource = sms ? result.phone_number : result.email
        const session = {
          id: result.session_id, provider_key: result.provider_key, external_id: sms ? result.external_id : '',
          resource_value: resource, status: 'active',
        }
        setCreated(previous => ({ ...previous, [domain]: session }))
        selectSession(session.id)
        setSource('session')
        target = result.provider_key + ' · ' + result.session_id
        if (sms) record(resource)
      } else if (action === 'sms/complete' || action === 'sms/cancel') {
        record(result.ok ? '成功' : '失败', !result.ok)
        refresh()
      } else {
        target = result.email || result.external_id || target
        record(result.code)
      }
    } catch (err) {
      const message = providerError(err)
      setError(message)
      if (sms) record(message, true)
    } finally {
      setBusy(undefined)
    }
  }

  function actionButton(action: SubmitAction, secondary = false) {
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
        <Button size="sm" variant="outline" onClick={() => { if (!sms) clearTargetResult(); refresh() }} disabled={loading || !!busy}>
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
                  clearTargetResult()
                  setDomain(type)
                  setSource('session')
                }} className={cn('flex items-center gap-2 border-b-2 py-3 font-medium', domain === type
                  ? 'border-[var(--accent)] text-[var(--text-accent)]' : 'border-transparent text-[var(--text-secondary)]')}>
                  <Icon size={16} />{domains[type]}
                </button>
              )
            })}
          </div>
          <form id={targetFormId} key={domain} onSubmit={e => e.preventDefault()} onChange={clearTargetResult}>
            <fieldset className="min-w-0 space-y-4 p-5" disabled={!!busy}>
              <div className="toolbar-strip" role="group" aria-label="目标来源">
                {(Object.keys(sources) as Source[]).map(mode => sms && mode === 'account' ? null : (
                  <Button key={mode} type="button" size="sm" variant="ghost" aria-pressed={source === mode}
                    className={source === mode ? 'bg-[var(--accent-soft)] text-[var(--text-accent)]' : undefined}
                    onClick={() => { if (mode !== source) { clearTargetResult(); setSource(mode) } }}>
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
                    <select name="provider_key" value={creating ? undefined : (selectedDirectProvider?.provider_key || '')} defaultValue={creating ? '' : undefined}
                      onChange={creating ? undefined : e => selectDirectProvider(e.target.value)} className="control-surface mt-2">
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
                  {!creating && sms && <label className="block">外部 ID（activation_id）<input name="external_id" className="control-surface mt-2" /></label>}
                  {!creating && !sms && (selectedDirectProvider && directFields ? <div key={selectedDirectProvider.provider_key} className="space-y-4">
                    {directFields.includes('email') && <label className="block">邮箱<input name="email" className="control-surface mt-2" /></label>}
                    {directFields.includes('external_id') && <label className="block">
                      {selectedDirectProvider.external_id_label || '外部 ID'}<input name="external_id" className="control-surface mt-2" />
                    </label>}
                  </div> : <p className="text-xs text-[var(--text-muted)]">请先选择服务商，将根据服务商自动显示所需字段。</p>)}
                </div>
              )}
              {creating && actionButton(sms ? 'sms/activations' : 'mailbox/accounts')}
              {!sms && source === 'direct' && actionButton('mailbox/sessions')}
              {!sms && (source === 'session' || source === 'account') && (
                <Button type="button" disabled={list.loading} onClick={e => loadMessages(new FormData(e.currentTarget.form!))}>
                  {list.loading && <LoaderCircle className="mr-2 animate-spin" size={15} />}
                  {list.data ? '刷新邮件' : '获取邮件'}
                </Button>
              )}
              {sms && !creating && (
                <div className="space-y-4 border-t border-[var(--border)] pt-4">
                  <div className="grid gap-4 sm:grid-cols-2">
                    <label>超时时间（秒）
                      <input type="number" name="timeout" min={1} max={180} defaultValue={120} className="control-surface mt-2" />
                    </label>
                  </div>
                  <div className="toolbar-strip">
                    {actionButton('sms/wait-code')}
                    {actionButton('sms/complete', true)}
                    {actionButton('sms/cancel', true)}
                  </div>
                </div>
              )}
              {error && <p role="alert" className="break-all text-red-500">{error}</p>}
            </fieldset>
          </form>
        </Card>
        {sms ? <ResultHistory entries={entries} clear={() => setEntries([])} />
          : <MailboxInbox list={list} detail={detail} loadMore={loadMessages} readMessage={readMessage} />}
      </div>
    </div>
  )
}

export default function ProviderWorkbench() {
  const [params] = useSearchParams()
  const id = params.get('session_id')?.trim() || ''
  return <Workbench key={id} initialId={id} />
}
