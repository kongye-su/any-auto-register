import { useEffect, useState, type Dispatch, type SetStateAction } from 'react'
import { getConfig, getConfigOptions, invalidateConfigCache, invalidateConfigOptionsCache } from '@/lib/app-data'
import type { ChoiceOption, ConfigOptionsResponse, ProviderDriver, ProviderField as ProviderFieldDef, ProviderOption, ProviderSetting } from '@/lib/config-options'
import { getCaptchaStrategyLabel } from '@/lib/config-options'
import { apiFetch } from '@/lib/utils'
import { Button } from '@/components/ui/button'
import { SearchableSelect } from '@/components/ui/searchable-select'
import { Badge } from '@/components/ui/badge'
import { Card } from '@/components/ui/card'
import { Save, Eye, EyeOff, Mail, Shield, Cpu, Plus, X, Orbit, Package2, MessageSquare, Network, type LucideIcon } from 'lucide-react'
import { cn } from '@/lib/utils'
import ProviderCards from '@/components/settings/ProviderCards'

const PROVIDER_TYPES = ['mailbox', 'captcha', 'sms', 'vision', 'proxy'] as const

type ProviderType = typeof PROVIDER_TYPES[number]

const PROVIDER_META: Record<ProviderType, {
  tabLabel: string
  icon: LucideIcon
  detailTitle: string
  addTitle: string
  createTitle: string
  addDialogHint: string
  usageHint: string
  usageHintClassName: string
  listTitle: string
  listDescription: (count: number) => string
  noAvailableText: string
  availableText: (count: number) => string
  emptyText: string
  metricLabel: string
}> = {
  mailbox: {
    tabLabel: '邮箱服务',
    icon: Mail,
    detailTitle: '邮箱 Provider 详情',
    addTitle: '新增邮箱 Provider',
    createTitle: '新建动态邮箱 Provider',
    addDialogHint: '从邮箱 provider catalog 中选择',
    usageHint: '只有在注册身份选择“系统邮箱”时，才会使用这里的邮箱服务配置。列表行内可以直接查看详情、编辑、设默认和删除。',
    usageHintClassName: 'rounded-lg border border-emerald-500/20 bg-emerald-500/10 px-4 py-3 text-sm text-[var(--text-secondary)]',
    listTitle: '邮箱 Provider 列表',
    listDescription: (count: number) => `${count} 个配置，支持查看详情、编辑、设默认、删除。`,
    noAvailableText: '当前没有可新增的邮箱 provider',
    availableText: (count: number) => `还有 ${count} 个邮箱 provider 可新增`,
    emptyText: '当前没有邮箱 provider 配置，请先新增一个 provider。',
    metricLabel: '邮箱服务',
  },
  captcha: {
    tabLabel: '验证服务',
    icon: Shield,
    detailTitle: '验证 Provider 详情',
    addTitle: '新增验证 Provider',
    createTitle: '新建动态验证 Provider',
    addDialogHint: '从验证 provider catalog 中选择',
    usageHint: '协议模式会按已启用顺序自动选择远程打码服务；浏览器模式使用当前默认的验证码 provider。列表行内可以直接查看详情、编辑、设默认、删除。',
    usageHintClassName: 'rounded-lg border border-amber-500/20 bg-amber-500/10 px-4 py-3 text-sm text-[var(--text-secondary)]',
    listTitle: '验证 Provider 列表',
    listDescription: (count: number) => `${count} 个配置，协议模式会依次读取这里的可用项。`,
    noAvailableText: '当前没有可新增的验证 provider',
    availableText: (count: number) => `还有 ${count} 个验证 provider 可新增`,
    emptyText: '当前没有验证 provider 配置，请先新增一个 provider。',
    metricLabel: '验证码服务',
  },
  sms: {
    tabLabel: '接码服务',
    icon: MessageSquare,
    detailTitle: '接码 Provider 详情',
    addTitle: '新增接码 Provider',
    createTitle: '新建动态接码 Provider',
    addDialogHint: '从接码 provider catalog 中选择',
    usageHint: '当平台需要手机号验证时，会按这里启用的接码 provider 创建临时号码并回填短信验证码。列表行内可以直接查看详情、编辑、设默认和删除。',
    usageHintClassName: 'rounded-lg border border-sky-500/20 bg-sky-500/10 px-4 py-3 text-sm text-[var(--text-secondary)]',
    listTitle: '接码 Provider 列表',
    listDescription: (count: number) => `${count} 个配置，补手机和短信校验会优先使用这里的默认项。`,
    noAvailableText: '当前没有可新增的接码 provider',
    availableText: (count: number) => `还有 ${count} 个接码 provider 可新增`,
    emptyText: '当前没有接码 provider 配置，请先新增一个 provider。',
    metricLabel: '接码服务',
  },

  vision: {
    tabLabel: '视觉服务',
    icon: Orbit,
    detailTitle: '视觉 Provider 详情',
    addTitle: '新增视觉 Provider',
    createTitle: '新建动态视觉 Provider',
    addDialogHint: '从视觉 provider catalog 中选择',
    usageHint: '视觉模型可用于需要图像理解的自动化任务。注册页不需要为每个任务单独选择模型。',
    usageHintClassName: 'rounded-lg border border-violet-500/20 bg-violet-500/10 px-4 py-3 text-sm text-[var(--text-secondary)]',
    listTitle: '视觉 Provider 列表',
    listDescription: (count: number) => `${count} 个配置，启用后可供需要视觉能力的流程读取。`,
    noAvailableText: '当前没有可新增的视觉 provider',
    availableText: (count: number) => `还有 ${count} 个视觉 provider 可新增`,
    emptyText: '当前没有视觉 provider 配置，请先新增一个 provider。',
    metricLabel: '视觉服务',
  },
  proxy: {
    tabLabel: '代理服务',
    icon: Network,
    detailTitle: '代理 Provider 详情',
    addTitle: '新增代理 Provider',
    createTitle: '新建代理 Provider',
    addDialogHint: '从代理服务目录中选择',
    usageHint: '在此配置动态代理服务及其默认项。',
    usageHintClassName: 'rounded-lg border border-[var(--accent-edge)] bg-[var(--accent-soft)] px-4 py-3 text-sm text-[var(--text-secondary)]',
    listTitle: '代理 Provider 列表',
    listDescription: count => `${count} 个配置`,
    noAvailableText: '当前没有可新增的代理 provider',
    availableText: count => `还有 ${count} 个代理 provider 可新增`,
    emptyText: '当前没有代理 provider 配置。',
    metricLabel: '代理服务',
  },
}

function SettingsMetric({
  label,
  value,
  icon: Icon,
}: {
  label: string
  value: string | number
  icon: LucideIcon
}) {
  return (
    <div className="rounded-lg border border-[var(--border)] bg-[var(--bg-pane)]/58 px-3 py-2.5">
      <div className="flex items-start justify-between gap-3">
        <div>
          <div className="text-[11px] tracking-[0.16em] text-[var(--text-muted)]">{label}</div>
          <div className="mt-0.5 text-lg font-semibold tracking-[-0.03em] text-[var(--text-primary)]">{value}</div>
        </div>
        <div className="flex h-8 w-8 items-center justify-center rounded-[12px] border border-[var(--border-soft)] bg-[var(--chip-bg)] text-[var(--accent)]">
          <Icon className="h-3.5 w-3.5" />
        </div>
      </div>
    </div>
  )
}

const TABS: { id: string; label: string; icon: LucideIcon; sections?: { section: string; desc?: string; items: ProviderFieldDef[] }[] }[] = [
  {
    id: 'register', label: '注册策略', icon: Cpu,
    sections: [{
      section: '默认注册策略',
      desc: '这里配置的是默认行为，账号列表和注册页会直接复用这些设置。',
      items: [
        { key: 'default_identity_provider', label: '默认注册身份' },
        { key: 'default_oauth_provider', label: '默认第三方入口', placeholder: '' },
        { key: 'default_executor', label: '默认执行方式' },
      ],
    }, {
      section: '浏览器复用',
      desc: '第三方账号走后台浏览器自动时，通常需要复用本机已登录浏览器。',
      items: [
        { key: 'oauth_email_hint', label: '预期登录邮箱', placeholder: 'your-account@example.com' },
        { key: 'chrome_user_data_dir', label: 'Chrome Profile 路径', placeholder: '~/Library/Application Support/Google/Chrome' },
        { key: 'chrome_cdp_url', label: 'Chrome CDP 地址', placeholder: 'http://localhost:9222' },
      ],
    }],
  },
  {
    id: 'mailbox', label: PROVIDER_META.mailbox.tabLabel, icon: PROVIDER_META.mailbox.icon,
    sections: [],
  },
  {
    id: 'captcha', label: PROVIDER_META.captcha.tabLabel, icon: PROVIDER_META.captcha.icon,
    sections: [],
  },
  {
    id: 'sms', label: PROVIDER_META.sms.tabLabel, icon: PROVIDER_META.sms.icon,
    sections: [],
  },
  {
    id: 'vision', label: PROVIDER_META.vision.tabLabel, icon: PROVIDER_META.vision.icon,
    sections: [],
  },
  {
    id: 'proxy', label: PROVIDER_META.proxy.tabLabel, icon: PROVIDER_META.proxy.icon,
    sections: [],
  },
  {
    id: 'chatgpt', label: 'ChatGPT', icon: Shield,
    sections: [{
      section: 'CPA 面板',
      desc: '注册完成后自动上传到 CPA 管理平台',
      items: [
        { key: 'cpa_api_url', label: 'API URL', placeholder: 'https://your-cpa.example.com' },
        { key: 'cpa_api_key', label: 'API Key', secret: true },
      ],
    }, {
      section: 'Team Manager',
      desc: '上传到自建 Team Manager 系统',
      items: [
        { key: 'team_manager_url', label: 'API URL', placeholder: 'https://your-tm.example.com' },
        { key: 'team_manager_key', label: 'API Key', secret: true },
      ],
    }, {
      section: 'Any2Api',
      desc: '同步账号到 Any2Api 服务，用于导出和对接',
      items: [
        { key: 'any2api_url', label: 'API URL', placeholder: 'https://your-any2api.example.com' },
        { key: 'any2api_password', label: 'Password', secret: true },
      ],
    }],
  },
]

type SecretControls = {
  showSecret: Record<string, boolean>
  setShowSecret: Dispatch<SetStateAction<Record<string, boolean>>>
}

function Field({ field, form, setForm, showSecret, setShowSecret, selectOptions }: SecretControls & {
  field: ProviderFieldDef
  form: Record<string, string>
  setForm: Dispatch<SetStateAction<Record<string, string>>>
  selectOptions?: ChoiceOption[]
}) {
  const { key, label, placeholder, secret } = field
  const options = (field.options && field.options.length > 0)
    ? field.options
    : ((selectOptions && selectOptions.length > 0) ? selectOptions : null)
  return (
    <div className="grid grid-cols-3 gap-4 items-center py-3 border-b border-white/5 last:border-0">
      <label className="text-sm text-[var(--text-secondary)] font-medium">{label}</label>
      <div className="col-span-2 relative">
        {options ? (
          <select
            value={form[key] || options[0].value}
            onChange={e => setForm(f => ({ ...f, [key]: e.target.value }))}
            className="control-surface appearance-none"
          >
            {options.map(o => <option key={o.value} value={o.value}>{o.label}</option>)}
          </select>
        ) : (
          <>
            <input
              type={secret && !showSecret[key] ? 'password' : 'text'}
              value={form[key] || ''}
              onChange={e => setForm(f => ({ ...f, [key]: e.target.value }))}
              placeholder={placeholder}
              className="control-surface pr-10"
            />
            {secret && (
              <button
                onClick={() => setShowSecret(s => ({ ...s, [key]: !s[key] }))}
                className="absolute right-3 top-2.5 text-[var(--text-muted)] hover:text-[var(--text-secondary)]"
              >
                {showSecret[key] ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
              </button>
            )}
          </>
        )}
      </div>
    </div>
  )
}

function ProviderField({ field, value, onChange, showSecret, setShowSecret, secretKey, disabled = false }: SecretControls & {
  field: ProviderFieldDef
  value?: string
  onChange: (value: string) => void
  secretKey: string
  disabled?: boolean
}) {
  const { label, placeholder, secret, type, options, asyncUrl, asyncValueKey = 'value', asyncLabelKey = 'label' } = field
  const requestKey = asyncUrl && JSON.stringify([asyncUrl, asyncValueKey, asyncLabelKey])
  const [asyncResult, setAsyncResult] = useState<{ key: string; options: ChoiceOption[] } | null>(null)
  const asyncOptions = asyncResult?.key === requestKey ? asyncResult?.options : undefined
  const asyncLoading = Boolean(requestKey && !asyncOptions)

  useEffect(() => {
    if (type !== 'async-select' || !asyncUrl || !requestKey) return
    let cancelled = false
    apiFetch(asyncUrl)
      .then((data: unknown[] | { domains?: unknown; data?: unknown } | null) => {
        const items: unknown[] = Array.isArray(data)
          ? data
          : Array.isArray(data?.domains)
            ? data.domains
            : Array.isArray(data?.data)
              ? data.data
              : []
        const next = items.filter(item => item != null).map(item => {
          if (typeof item === 'object') {
            const option = item as Record<string, unknown>
            const optionValue = String(option[asyncValueKey] ?? option.name ?? option.id ?? '')
            const optionLabel = String(option[asyncLabelKey] ?? option.name ?? optionValue)
            return { value: optionValue, label: optionLabel }
          }
          return { value: String(item), label: String(item) }
        }).filter((item: { value: string }) => item.value)
        if (!cancelled) setAsyncResult({ key: requestKey, options: next })
      })
      .catch(() => { if (!cancelled) setAsyncResult({ key: requestKey, options: [] }) })
    return () => { cancelled = true }
  }, [asyncUrl, asyncLabelKey, asyncValueKey, requestKey, type])

  return (
    <div className="grid grid-cols-3 gap-4 items-center py-3 border-b border-white/5 last:border-0">
      <label className="text-sm text-[var(--text-secondary)] font-medium">{label}</label>
      <div className="col-span-2 relative">
        {type === 'async-select' ? (
          asyncLoading ? (
            <div className="control-surface text-sm text-[var(--text-muted)]">加载域名中...</div>
          ) : (
            <SearchableSelect
              value={value || ''}
              onChange={onChange}
              disabled={disabled}
              options={asyncOptions ?? []}
              ariaLabel={label}
              placeholder={placeholder || '请选择域名...'}
            />
          )
        ) : type === 'select' && options?.length ? (
          <select
            value={value || options[0]?.value || ''}
            onChange={e => onChange(e.target.value)}
            disabled={disabled}
            className="control-surface appearance-none disabled:opacity-70"
          >
            {options.map(o => <option key={o.value} value={o.value}>{o.label}</option>)}
          </select>
        ) : type === 'textarea' ? (
          <textarea
            value={value || ''}
            onChange={e => onChange(e.target.value)}
            disabled={disabled}
            placeholder={placeholder}
            rows={3}
            className="control-surface pr-10 disabled:opacity-70 resize-y"
          />
        ) : (
          <>
            <input
              type={secret && !showSecret[secretKey] ? 'password' : 'text'}
              value={value || ''}
              onChange={e => onChange(e.target.value)}
              disabled={disabled}
              placeholder={placeholder}
              autoComplete="new-password"
              data-1p-ignore
              data-lpignore="true"
              className="control-surface pr-10 disabled:opacity-70"
            />
            {secret && (
              <button
                onClick={() => setShowSecret(s => ({ ...s, [secretKey]: !s[secretKey] }))}
                disabled={disabled}
                className="absolute right-3 top-2.5 text-[var(--text-muted)] hover:text-[var(--text-secondary)]"
              >
                {showSecret[secretKey] ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
              </button>
            )}
          </>
        )}
      </div>
    </div>
  )
}

function HeroSmsTools({ item }: { item: ProviderSetting }) {
  const [loading, setLoading] = useState('')
  const [message, setMessage] = useState('')

  const payload = () => ({
    api_key: item.auth?.herosms_api_key || '',
    service: item.config?.sms_service || 'dr',
    country: item.config?.sms_country || '187',
  })

  const queryBalance = async () => {
    setLoading('balance')
    setMessage('')
    try {
      const data = await apiFetch('/providers/sms/herosms/balance', {
        method: 'POST',
        body: JSON.stringify(payload()),
      })
      setMessage(`余额: $${Number(data.balance ?? 0).toFixed(3)}`)
    } catch (e) {
      setMessage(e instanceof Error && e.message ? e.message : '余额查询失败')
    } finally {
      setLoading('')
    }
  }

  const queryPrice = async () => {
    setLoading('price')
    setMessage('')
    try {
      const data = await apiFetch('/providers/sms/herosms/prices', {
        method: 'POST',
        body: JSON.stringify(payload()),
      })
      const prices = data.prices || {}
      const country = payload().country
      const service = payload().service
      const current = prices?.[country]?.[service]
      if (current) {
        setMessage(`当前价格: $${current.cost}，可用数量: ${current.count}`)
      } else {
        setMessage('未找到当前服务/国家的价格信息')
      }
    } catch (e) {
      setMessage(e instanceof Error && e.message ? e.message : '价格查询失败')
    } finally {
      setLoading('')
    }
  }

  return (
    <div className="rounded-xl border border-sky-500/20 bg-sky-500/10 px-3 py-3 text-xs text-[var(--text-secondary)]">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <div className="font-medium text-[var(--text-primary)]">HeroSMS 工具</div>
          <div className="mt-1 text-[var(--text-muted)]">使用当前 API Key、服务代码和国家 ID 查询余额/价格。</div>
        </div>
        <div className="flex gap-2">
          <Button size="sm" variant="outline" onClick={queryBalance} disabled={Boolean(loading)}>
            {loading === 'balance' ? '查询中...' : '查余额'}
          </Button>
          <Button size="sm" variant="outline" onClick={queryPrice} disabled={Boolean(loading)}>
            {loading === 'price' ? '查询中...' : '查价格'}
          </Button>
        </div>
      </div>
      {message ? <div className="mt-2 text-[var(--text-primary)]">{message}</div> : null}
    </div>
  )
}

function ProviderDetailModal({
  title,
  item,
  readOnly,
  saving,
  saved,
  showSecret,
  setShowSecret,
  onClose,
  onEdit,
  onChangeName,
  onChangeField,
  onSave,
}: {
  title: string
  item: ProviderSetting
  readOnly: boolean
  saving: boolean
  saved: boolean
  showSecret: Record<string, boolean>
  setShowSecret: Dispatch<SetStateAction<Record<string, boolean>>>
  onClose: () => void
  onEdit: () => void
  onChangeName: (value: string) => void
  onChangeField: (field: ProviderFieldDef, value: string) => void
  onSave: () => void
}) {
  return (
    <div className="dialog-backdrop" onClick={onClose}>
      <div className="dialog-panel dialog-panel-md flex flex-col" onClick={e => e.stopPropagation()}>
        <div className="flex-shrink-0 flex items-center justify-between px-6 py-4 border-b border-[var(--border)]">
          <div>
            <h2 className="text-base font-semibold text-[var(--text-primary)]">{title}</h2>
            <p className="text-xs text-[var(--text-muted)] mt-0.5">{item.display_name || item.catalog_label} · {item.provider_key}</p>
          </div>
          <button onClick={onClose} className="text-[var(--text-muted)] hover:text-[var(--text-primary)]"><X className="h-4 w-4" /></button>
        </div>
        <div className="flex-1 overflow-y-auto px-6 py-4 space-y-3">
          {item.is_default && <Badge variant="success">默认 Provider</Badge>}
          {item.description ? (
            <div className="rounded-xl border border-[var(--border)] bg-[var(--bg-hover)] px-3 py-2 text-xs text-[var(--text-secondary)]">
              {item.description}
            </div>
          ) : null}
          {item.provider_type === 'sms' && item.provider_key === 'herosms' ? (
            <HeroSmsTools item={item} />
          ) : null}
          <div className="grid grid-cols-3 gap-4 items-center py-3 border-b border-white/5">
            <label className="text-sm text-[var(--text-secondary)] font-medium">配置名称</label>
            <div className="col-span-2">
              <input
                type="text"
                value={item.display_name || ''}
                onChange={e => onChangeName(e.target.value)}
                disabled={readOnly}
                placeholder={item.catalog_label}
                className="control-surface disabled:opacity-70"
              />
            </div>
          </div>
          {item.fields.length === 0 ? (
            <div className="text-sm text-[var(--text-muted)] py-3">这个 provider 当前无需额外配置。</div>
          ) : (
            <GroupedProviderFields
              fields={item.fields}
              getValue={(field: ProviderFieldDef) => field.category === 'auth' ? item.auth?.[field.key] : item.config?.[field.key]}
              onChangeField={(field: ProviderFieldDef, value: string) => onChangeField(field, value)}
              showSecret={showSecret}
              setShowSecret={setShowSecret}
              secretKeyPrefix={item.provider_key}
              disabled={readOnly}
            />
          )}
        </div>
        <div className="flex-shrink-0 flex gap-3 px-6 py-4 border-t border-[var(--border)]">
          {readOnly ? (
            <>
              <Button onClick={onEdit} className="flex-1">切换到编辑</Button>
              <Button variant="outline" onClick={onClose} className="flex-1">关闭</Button>
            </>
          ) : (
            <>
              <Button onClick={onSave} disabled={saving} className="flex-1">
                <Save className="h-4 w-4 mr-2" />
                {saved ? '已保存 ✓' : saving ? '保存中...' : '保存'}
              </Button>
              <Button variant="outline" onClick={onClose} className="flex-1">取消</Button>
            </>
          )}
        </div>
      </div>
    </div>
  )
}

function AddProviderModal({
  title,
  subtitle,
  providers,
  selectedKey,
  creating,
  onSelect,
  onClose,
  onCreate,
}: {
  title: string
  subtitle: string
  providers: ProviderOption[]
  selectedKey: string
  creating: boolean
  onSelect: (value: string) => void
  onClose: () => void
  onCreate: (providerKey: string) => void
}) {
  return (
    <div className="dialog-backdrop" onClick={onClose}>
      <div className="dialog-panel dialog-panel-sm" onClick={e => e.stopPropagation()}>
        <div className="flex items-center justify-between px-6 py-4 border-b border-[var(--border)]">
          <div>
            <h2 className="text-base font-semibold text-[var(--text-primary)]">{title}</h2>
            <p className="text-xs text-[var(--text-muted)] mt-0.5">{subtitle}</p>
          </div>
          <button onClick={onClose} className="text-[var(--text-muted)] hover:text-[var(--text-primary)]"><X className="h-4 w-4" /></button>
        </div>
        <div className="px-6 py-4">
          {providers.length === 0 ? (
            <div className="empty-state-panel">
              当前可新增的 provider 已全部加入列表。
            </div>
          ) : (
            <div className="space-y-3">
              <label className="block text-sm text-[var(--text-secondary)]">选择 Provider</label>
              <select
                value={selectedKey}
                onChange={e => onSelect(e.target.value)}
                className="control-surface appearance-none"
              >
                {providers.map((provider: ProviderOption) => (
                  <option key={provider.value} value={provider.value}>{provider.label}</option>
                ))}
              </select>
              {providers.find((provider: ProviderOption) => provider.value === selectedKey)?.description ? (
                <div className="rounded-xl border border-[var(--border)] bg-[var(--bg-hover)] px-3 py-2 text-xs text-[var(--text-secondary)]">
                  {providers.find((provider: ProviderOption) => provider.value === selectedKey)?.description}
                </div>
              ) : null}
            </div>
          )}
        </div>
        <div className="flex gap-3 px-6 py-4 border-t border-[var(--border)]">
          <Button
            onClick={() => onCreate(selectedKey)}
            disabled={providers.length === 0 || !selectedKey || creating}
            className="flex-1"
          >
            <Plus className="h-4 w-4 mr-2" />
            {creating ? '新增中...' : '新增'}
          </Button>
          <Button variant="outline" onClick={onClose} className="flex-1">取消</Button>
        </div>
      </div>
    </div>
  )
}

const FIELD_CATEGORY_LABELS: Record<string, string> = {
  connection: '连接与端点',
  auth: '认证',
  identity: '邮箱身份',
}

function GroupedProviderFields({
  fields,
  getValue,
  onChangeField,
  showSecret,
  setShowSecret,
  secretKeyPrefix,
  disabled = false,
}: {
  fields: ProviderFieldDef[]
  getValue: (field: ProviderFieldDef) => string
  onChangeField: (field: ProviderFieldDef, value: string) => void
  showSecret: Record<string, boolean>
  setShowSecret: React.Dispatch<React.SetStateAction<Record<string, boolean>>>
  secretKeyPrefix: string
  disabled?: boolean
}) {
  const grouped = fields.reduce<Record<string, ProviderFieldDef[]>>((acc, field) => {
    const cat = field.category || 'other'
    if (!acc[cat]) acc[cat] = []
    acc[cat].push(field)
    return acc
  }, {})

  const categoryOrder = ['auth', 'identity', 'connection', 'other']
  const sortedCategories = Object.keys(grouped).sort((a, b) => {
    const ia = categoryOrder.indexOf(a)
    const ib = categoryOrder.indexOf(b)
    return (ia === -1 ? 99 : ia) - (ib === -1 ? 99 : ib)
  })

  return (
    <>
      {sortedCategories.map(cat => (
        <div key={cat}>
          <div className="text-xs font-semibold text-[var(--text-muted)] uppercase tracking-wider mt-4 mb-1 pt-2 border-t border-white/5">
            {FIELD_CATEGORY_LABELS[cat] || cat}
          </div>
          {grouped[cat].map(field => (
            <ProviderField
              key={field.key}
              field={field}
              value={getValue(field)}
              onChange={(value: string) => onChangeField(field, value)}
              showSecret={showSecret}
              setShowSecret={setShowSecret}
              secretKey={`${secretKeyPrefix}:${field.key}`}
              disabled={disabled}
            />
          ))}
        </div>
      ))}
    </>
  )
}

type ProviderDefinitionForm = Pick<ProviderSetting, 'config' | 'auth'> & {
  provider_key: string
  label: string
  description: string
  driver_type: string
}

const EMPTY_PROVIDER_DEFINITION: ProviderDefinitionForm = {
  provider_key: '', label: '', description: '', driver_type: '', config: {}, auth: {},
}

function CreateProviderDefinitionModal({
  title,
  providerType,
  drivers,
  form,
  creating,
  showSecret,
  setShowSecret,
  onChange,
  onClose,
  onCreate,
}: {
  title: string
  providerType: ProviderType
  drivers: ProviderDriver[]
  form: ProviderDefinitionForm
  creating: boolean
  showSecret: Record<string, boolean>
  setShowSecret: Dispatch<SetStateAction<Record<string, boolean>>>
  onChange: <Key extends keyof ProviderDefinitionForm>(key: Key, value: ProviderDefinitionForm[Key]) => void
  onClose: () => void
  onCreate: () => void
}) {
  const currentDriver = drivers.find(item => item.driver_type === form.driver_type)
  const currentFields = currentDriver?.fields || []

  return (
    <div className="dialog-backdrop" onClick={onClose}>
      <div className="dialog-panel dialog-panel-md flex flex-col" onClick={e => e.stopPropagation()}>
        <div className="flex-shrink-0 flex items-center justify-between px-6 py-4 border-b border-[var(--border)]">
          <div>
            <h2 className="text-base font-semibold text-[var(--text-primary)]">{title}</h2>
            <p className="text-xs text-[var(--text-muted)] mt-0.5">新增一个动态 provider definition，并同时创建首个可用配置。</p>
          </div>
          <button onClick={onClose} className="text-[var(--text-muted)] hover:text-[var(--text-primary)]"><X className="h-4 w-4" /></button>
        </div>
        <div className="flex-1 overflow-y-auto px-6 py-4 space-y-3">
          <div className="grid grid-cols-3 gap-4 items-center py-3 border-b border-white/5">
            <label className="text-sm text-[var(--text-secondary)] font-medium">Provider 名称</label>
            <div className="col-span-2">
              <input value={form.label} onChange={e => onChange('label', e.target.value)} placeholder="My Provider" className="control-surface" />
            </div>
          </div>
          <div className="grid grid-cols-3 gap-4 items-center py-3 border-b border-white/5">
            <label className="text-sm text-[var(--text-secondary)] font-medium">Provider Key</label>
            <div className="col-span-2">
              <input value={form.provider_key} onChange={e => onChange('provider_key', e.target.value)} placeholder="my_provider" className="control-surface" />
            </div>
          </div>
          <div className="grid grid-cols-3 gap-4 items-center py-3 border-b border-white/5">
            <label className="text-sm text-[var(--text-secondary)] font-medium">描述</label>
            <div className="col-span-2">
              <input value={form.description} onChange={e => onChange('description', e.target.value)} placeholder="可选" className="control-surface" />
            </div>
          </div>
          <div className="grid grid-cols-3 gap-4 items-center py-3 border-b border-white/5">
            <label className="text-sm text-[var(--text-secondary)] font-medium">驱动族</label>
            <div className="col-span-2">
              <select value={form.driver_type} onChange={e => onChange('driver_type', e.target.value)} className="control-surface appearance-none">
                {drivers.map((driver: ProviderDriver) => (
                  <option key={driver.driver_type} value={driver.driver_type}>{driver.label}</option>
                ))}
              </select>
              {currentDriver?.description ? <p className="mt-2 text-xs text-[var(--text-muted)]">{currentDriver.description}</p> : null}
            </div>
          </div>
          {currentFields.length === 0 ? (
            <div className="text-sm text-[var(--text-muted)] py-3">这个驱动族当前无需额外配置字段。</div>
          ) : (
            <GroupedProviderFields
              fields={currentFields}
              getValue={(field: ProviderFieldDef) => field.category === 'auth' ? form.auth[field.key] : form.config[field.key]}
              onChangeField={(field: ProviderFieldDef, value: string) => {
                if (field.category === 'auth') {
                  onChange('auth', { ...form.auth, [field.key]: value })
                } else {
                  onChange('config', { ...form.config, [field.key]: value })
                }
              }}
              showSecret={showSecret}
              setShowSecret={setShowSecret}
              secretKeyPrefix={`create:${providerType}`}
            />
          )}
        </div>
        <div className="flex-shrink-0 flex gap-3 px-6 py-4 border-t border-[var(--border)]">
          <Button onClick={onCreate} disabled={creating} className="flex-1">
            <Plus className="h-4 w-4 mr-2" />
            {creating ? '创建中...' : '创建并启用'}
          </Button>
          <Button variant="outline" onClick={onClose} className="flex-1">取消</Button>
        </div>
      </div>
    </div>
  )
}

export default function Settings({ embedded, defaultTab }: { embedded?: boolean; defaultTab?: string }) {
  const [selectedTab, setSelectedTab] = useState(defaultTab || 'register')
  const activeTab = embedded && defaultTab ? defaultTab : selectedTab
  const [form, setForm] = useState<Record<string, string>>({})
  const [configOptions, setConfigOptions] = useState<ConfigOptionsResponse>({
    mailbox_providers: [],
    captcha_providers: [],
    sms_providers: [],
    vision_providers: [],
    proxy_providers: [],
    mailbox_drivers: [],
    captcha_drivers: [],
    sms_drivers: [],
    vision_drivers: [],
    proxy_drivers: [],
    mailbox_settings: [],
    captcha_settings: [],
    sms_settings: [],
    vision_settings: [],
    proxy_settings: [],
    captcha_policy: {},
    executor_options: [],
    identity_mode_options: [],
    oauth_provider_options: [],
  })
  const [providerSettings, setProviderSettings] = useState<Record<ProviderType, ProviderSetting[]>>({ mailbox: [], captcha: [], sms: [], vision: [], proxy: [] })
  const [newProviderKey, setNewProviderKey] = useState<Record<ProviderType, string>>({ mailbox: '', captcha: '', sms: '', vision: '', proxy: '' })
  const [providerDialog, setProviderDialog] = useState<{ providerType: ProviderType | null; providerKey: string; readOnly: boolean }>({ providerType: null, providerKey: '', readOnly: false })
  const [providerAddDialog, setProviderAddDialog] = useState<ProviderType | null>(null)
  const [providerCreateDialog, setProviderCreateDialog] = useState<ProviderType | null>(null)
  const [providerDefinitionCreating, setProviderDefinitionCreating] = useState<Record<string, boolean>>({})
  const [providerDefinitionForm, setProviderDefinitionForm] = useState<Record<ProviderType, ProviderDefinitionForm>>({
    mailbox: EMPTY_PROVIDER_DEFINITION,
    captcha: EMPTY_PROVIDER_DEFINITION,
    sms: EMPTY_PROVIDER_DEFINITION,
    vision: EMPTY_PROVIDER_DEFINITION,
    proxy: EMPTY_PROVIDER_DEFINITION,
  })
  const [optionsError, setOptionsError] = useState('')
  const [providerNotice, setProviderNotice] = useState<Record<ProviderType, string>>({ mailbox: '', captcha: '', sms: '', vision: '', proxy: '' })
  const [providerError, setProviderError] = useState<Record<ProviderType, string>>({ mailbox: '', captcha: '', sms: '', vision: '', proxy: '' })
  const [showSecret, setShowSecret] = useState<Record<string, boolean>>({})
  const [saving, setSaving] = useState(false)
  const [saved, setSaved] = useState(false)
  const [providerSaving, setProviderSaving] = useState<Record<string, boolean>>({})
  const [providerSaved, setProviderSaved] = useState<Record<string, boolean>>({})
  const [providerCreating, setProviderCreating] = useState<Record<string, boolean>>({})
  const [solverRunning] = useState<boolean | null>(null)

  const loadConfigData = async () => {
    const [cfg, options] = await Promise.all([
      getConfig().catch(() => ({})),
      getConfigOptions().catch(() => null),
    ])
    setForm(cfg)
    if (options) {
      setConfigOptions(options)
      const nextMailbox = options.mailbox_settings || []
      const nextCaptcha = options.captcha_settings || []
      const nextSms = options.sms_settings || []
      const nextVision = options.vision_settings || []
      setProviderSettings({
        mailbox: nextMailbox,
        captcha: nextCaptcha,
        sms: nextSms,
        vision: nextVision,
        proxy: options.proxy_settings || [],
      })
      setOptionsError('')
    } else {
      setConfigOptions({
        mailbox_providers: [],
        captcha_providers: [],
        sms_providers: [],
        vision_providers: [],
        proxy_providers: [],
        mailbox_drivers: [],
        captcha_drivers: [],
        sms_drivers: [],
        vision_drivers: [],
        proxy_drivers: [],
        mailbox_settings: [],
        captcha_settings: [],
        sms_settings: [],
        vision_settings: [],
        proxy_settings: [],
        captcha_policy: {},
        executor_options: [],
        identity_mode_options: [],
        oauth_provider_options: [],
      })
      setProviderSettings({ mailbox: [], captcha: [], sms: [], vision: [], proxy: [] })
      setOptionsError('未加载到 provider 元数据。请重启后端后刷新页面。')
    }
  }

  useEffect(() => {
    loadConfigData()
  }, [])

  const save = async () => {
    setSaving(true)
    try {
      await apiFetch('/config', { method: 'PUT', body: JSON.stringify({ data: form }) })
      invalidateConfigCache()
      setSaved(true); setTimeout(() => setSaved(false), 2000)
    } finally { setSaving(false) }
  }

  const tab = TABS.find(t => t.id === activeTab) ?? TABS[0]
  const sections = tab.sections ?? []
  const getSelectOptions = (key: string) => {
    if (key === 'default_executor') return configOptions.executor_options || []
    if (key === 'default_identity_provider') return configOptions.identity_mode_options || []
    if (key === 'default_oauth_provider') {
      return [
        { label: '不预选，由当前页面选择', value: '' },
        ...((configOptions.oauth_provider_options || []).filter(option => option.value !== '')),
      ]
    }
    return []
  }
  const mailboxCatalog = configOptions.mailbox_providers || []
  const captchaCatalog = configOptions.captcha_providers || []
  const smsCatalog = configOptions.sms_providers || []
  const visionCatalog = configOptions.vision_providers || []
  const proxyCatalog = configOptions.proxy_providers || []
  const mailboxDrivers = configOptions.mailbox_drivers || []
  const captchaDrivers = configOptions.captcha_drivers || []
  const smsDrivers = configOptions.sms_drivers || []
  const visionDrivers = configOptions.vision_drivers || []
  const proxyDrivers = configOptions.proxy_drivers || []
  const providerCatalogs: Record<ProviderType, ProviderOption[]> = {
    mailbox: mailboxCatalog,
    captcha: captchaCatalog,
    sms: smsCatalog,
    vision: visionCatalog,
    proxy: proxyCatalog,
  }
  const providerDrivers: Record<ProviderType, ProviderDriver[]> = {
    mailbox: mailboxDrivers,
    captcha: captchaDrivers,
    sms: smsDrivers,
    vision: visionDrivers,
    proxy: proxyDrivers,
  }
  const unusedProviders: Record<ProviderType, ProviderOption[]> = {
    mailbox: mailboxCatalog.filter(item => !providerSettings.mailbox.some(setting => setting.provider_key === item.value)),
    captcha: captchaCatalog.filter(item => !providerSettings.captcha.some(setting => setting.provider_key === item.value)),
    sms: smsCatalog.filter(item => !providerSettings.sms.some(setting => setting.provider_key === item.value)),
    vision: visionCatalog.filter(item => !providerSettings.vision.some(setting => setting.provider_key === item.value)),
    proxy: proxyCatalog.filter(item => !providerSettings.proxy.some(setting => setting.definition_id === item.id)),
  }

  const addCandidates = providerAddDialog ? unusedProviders[providerAddDialog] : []
  const requestedProviderKey = providerAddDialog ? newProviderKey[providerAddDialog] : ''
  const selectedProviderKey = addCandidates.some(item => item.value === requestedProviderKey)
    ? requestedProviderKey
    : addCandidates[0]?.value || ''

  const getErrorMessage = (error: unknown, fallback: string) => {
    if (error instanceof Error && error.message) {
      return error.message
    }
    return fallback
  }

  const updateProviderDefinitionForm = <Key extends keyof ProviderDefinitionForm>(providerType: ProviderType, key: Key, value: ProviderDefinitionForm[Key]) => {
    setProviderDefinitionForm(current => {
      const next = {
        ...current,
        [providerType]: {
          ...current[providerType],
          [key]: value,
        },
      }
      if (key === 'driver_type') {
        next[providerType].config = {}
        next[providerType].auth = {}
      }
      return next
    })
  }

  const updateProviderSetting = (providerType: ProviderType, providerKey: string, updater: (item: ProviderSetting) => ProviderSetting) => {
    setProviderSettings(current => ({
      ...current,
      [providerType]: current[providerType].map(item => item.provider_key === providerKey ? updater(item) : item),
    }))
  }

  const updateProviderSettingField = (providerType: ProviderType, providerKey: string, field: ProviderFieldDef, value: string) => {
    updateProviderSetting(providerType, providerKey, item => {
      if (field.category === 'auth') {
        return { ...item, auth: { ...item.auth, [field.key]: value } }
      }
      return { ...item, config: { ...item.config, [field.key]: value } }
    })
  }

  const saveProviderSetting = async (providerType: ProviderType, item: ProviderSetting) => {
    const stateKey = `${providerType}:${item.provider_key}`
    setProviderSaving(current => ({ ...current, [stateKey]: true }))
    setProviderError(current => ({ ...current, [providerType]: '' }))
    try {
      await apiFetch(`/provider-settings/${item.definition_id}`, {
        method: 'PUT',
        body: JSON.stringify({
          display_name: item.display_name,
          enabled: item.enabled,
          is_default: item.is_default,
          config: item.config,
          auth: item.auth,
        }),
      })
      invalidateConfigOptionsCache()
      invalidateConfigCache()
      await loadConfigData()
      setProviderNotice(current => ({ ...current, [providerType]: `已保存 ${item.catalog_label || item.provider_key} 配置` }))
      setProviderSaved(current => ({ ...current, [stateKey]: true }))
      setTimeout(() => setProviderSaved(current => ({ ...current, [stateKey]: false })), 2000)
    } catch (error) {
      setProviderError(current => ({ ...current, [providerType]: getErrorMessage(error, '保存 provider 配置失败') }))
    } finally {
      setProviderSaving(current => ({ ...current, [stateKey]: false }))
    }
  }

  const createProviderSetting = async (providerType: ProviderType, providerKey: string) => {
    if (!providerKey) return
    const catalog = providerCatalogs[providerType].find(item => item.value === providerKey)
    if (!catalog) return
    const existing = providerSettings[providerType].some(item => item.provider_key === providerKey)
    if (existing) {
      setProviderDialog({ providerType, providerKey, readOnly: false })
      return
    }
    const stateKey = `${providerType}:${providerKey}`
    setProviderCreating(current => ({ ...current, [stateKey]: true }))
    setProviderError(current => ({ ...current, [providerType]: '' }))
    try {
      await apiFetch('/provider-settings', {
        method: 'POST',
        body: JSON.stringify({
          definition_id: catalog.id,
          display_name: catalog.label,
          enabled: true,
          is_default: providerSettings[providerType].length === 0,
          config: {},
          auth: {},
        }),
      })
      invalidateConfigOptionsCache()
      await loadConfigData()
      setProviderNotice(current => ({ ...current, [providerType]: `已新增 ${catalog.label}` }))
      setProviderAddDialog(null)
    } catch (error) {
      setProviderError(current => ({ ...current, [providerType]: getErrorMessage(error, '新增 provider 失败') }))
    } finally {
      setProviderCreating(current => ({ ...current, [stateKey]: false }))
    }
  }

  const createProviderDefinitionAndSetting = async (providerType: ProviderType) => {
    const payload = providerDefinitionForm[providerType]
    const driverList = providerDrivers[providerType]
    const driver = driverList.find(item => item.driver_type === payload.driver_type) || null
    const definitionKey = `${providerType}:${payload.provider_key || 'new'}`
    if (!payload.provider_key || !payload.label || !payload.driver_type) {
      setProviderError(current => ({ ...current, [providerType]: '请先填写 Provider 名称、Key 和驱动族' }))
      return
    }
    setProviderDefinitionCreating(current => ({ ...current, [definitionKey]: true }))
    setProviderError(current => ({ ...current, [providerType]: '' }))
    try {
      const existing = providerCatalogs[providerType].find(item => item.value === payload.provider_key)
      const sameDriver = existing?.driver_type === payload.driver_type
      const definitionPath = existing ? `/provider-definitions/${existing.id}` : '/provider-definitions'
      const definition: { item: ProviderOption } = await apiFetch(definitionPath, {
        method: existing ? 'PUT' : 'POST',
        body: JSON.stringify({
          provider_type: providerType,
          provider_key: payload.provider_key,
          label: payload.label,
          description: payload.description || '',
          driver_type: payload.driver_type,
          metadata: sameDriver && existing && 'metadata' in existing ? existing.metadata : undefined,
        }),
      })
      const setting = providerSettings[providerType].find(item => item.definition_id === definition.item.id)
      await apiFetch(setting ? `/provider-settings/${setting.definition_id}` : '/provider-settings', {
        method: setting ? 'PUT' : 'POST',
        body: JSON.stringify({
          definition_id: setting ? undefined : definition.item.id,
          display_name: payload.label,
          enabled: true,
          is_default: setting?.is_default ?? (providerSettings[providerType].length === 0),
          config: sameDriver ? { ...setting?.config, ...payload.config } : payload.config,
          auth: sameDriver ? { ...setting?.auth, ...payload.auth } : payload.auth,
        }),
      })
      invalidateConfigOptionsCache()
      await loadConfigData()
      setProviderNotice(current => ({ ...current, [providerType]: `已保存动态 provider ${payload.label}` }))
      setProviderCreateDialog(null)
      setProviderDefinitionForm(current => ({
        ...current,
        [providerType]: {
          ...EMPTY_PROVIDER_DEFINITION,
          driver_type: driver?.driver_type || '',
        },
      }))
    } catch (error) {
      setProviderError(current => ({ ...current, [providerType]: getErrorMessage(error, '创建动态 provider 失败') }))
    } finally {
      setProviderDefinitionCreating(current => ({ ...current, [definitionKey]: false }))
    }
  }

  const dialogItem = providerDialog.providerType
    ? providerSettings[providerDialog.providerType].find(item => item.provider_key === providerDialog.providerKey) || null
    : null

  const mailboxCount = providerSettings.mailbox.length
  const captchaCount = providerSettings.captcha.length
  const smsCount = providerSettings.sms.length
  const solverLabel = solverRunning === null ? '—' : solverRunning ? '运行中' : '未运行'
  const currentTabMeta = TABS.find(item => item.id === activeTab) ?? TABS[0]
  const currentProviderTab = PROVIDER_TYPES.includes(activeTab as ProviderType) ? activeTab as ProviderType : null

  const renderProviderPanel = (providerType: ProviderType) => {
    const meta = PROVIDER_META[providerType]
    const catalog = providerCatalogs[providerType] || []
    const settings = providerSettings[providerType]

    return (
      <>
        {optionsError && (
          <div className="rounded-lg border border-red-500/20 bg-red-500/10 px-4 py-3 text-sm text-red-300">
            {optionsError}
          </div>
        )}
        {providerError[providerType] && (
          <div className="rounded-lg border border-red-500/20 bg-red-500/10 px-4 py-3 text-sm text-red-300">
            {providerError[providerType]}
          </div>
        )}
        {providerNotice[providerType] && !providerError[providerType] && (
          <div className="rounded-lg border border-emerald-500/20 bg-emerald-500/10 px-4 py-3 text-sm text-emerald-200">
            {providerNotice[providerType]}
          </div>
        )}
        <div className="rounded-lg border border-[var(--accent-edge)] bg-[var(--accent-soft)] px-4 py-3 text-sm text-[var(--text-secondary)]">
          {meta.usageHint}
        </div>
        {providerType === 'captcha' && (
          <div className="rounded-xl border border-[var(--border)] bg-[var(--bg-card)] p-5">
            <div className="mb-2">
              <h3 className="text-sm font-semibold text-[var(--text-primary)]">当前策略</h3>
            </div>
            <div className="text-sm text-[var(--text-secondary)]">{getCaptchaStrategyLabel('protocol', configOptions.captcha_policy, configOptions.captcha_providers)}</div>
            <div className="text-sm text-[var(--text-secondary)] mt-2">{getCaptchaStrategyLabel('headless', configOptions.captcha_policy, configOptions.captcha_providers)}</div>
          </div>
        )}
        <ProviderCards
          providerType={providerType}
          catalog={catalog}
          settings={settings}
          onReload={loadConfigData}
          onCreateCustom={() => {
            // Reset form before opening
            const drivers = providerDrivers[providerType] || []
            const firstDriver = drivers[0]
            setProviderDefinitionForm(current => ({
              ...current,
              [providerType]: {
                ...EMPTY_PROVIDER_DEFINITION,
                driver_type: firstDriver?.driver_type || '',
              },
            }))
            setProviderCreateDialog(providerType)
          }}
        />
      </>
    )
  }

  return (
    <div className="space-y-4">
      {!embedded && (
        <Card className="overflow-hidden p-2.5">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex flex-wrap items-center gap-2">
              <div className="text-sm font-semibold text-[var(--text-primary)]">配置</div>
              <Badge variant="default">{currentTabMeta.label}</Badge>
              <Badge variant={solverRunning ? 'success' : solverRunning === false ? 'danger' : 'secondary'}>{solverLabel}</Badge>
            </div>
          </div>
        </Card>
      )}

      {!embedded && (
        <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-5">
          <SettingsMetric label={PROVIDER_META.mailbox.metricLabel} value={mailboxCount} icon={PROVIDER_META.mailbox.icon} />
          <SettingsMetric label={PROVIDER_META.captcha.metricLabel} value={captchaCount} icon={PROVIDER_META.captcha.icon} />
          <SettingsMetric label={PROVIDER_META.sms.metricLabel} value={smsCount} icon={PROVIDER_META.sms.icon} />
          <SettingsMetric label="求解器" value={solverLabel} icon={Orbit} />
          <SettingsMetric label="模块" value={TABS.length} icon={Package2} />
        </div>
      )}

      {/* Horizontal tab bar — only show when not navigated via sidebar */}
      {!(embedded && defaultTab) && (
      <div className="flex flex-wrap gap-1.5 rounded-xl border border-[var(--border)] bg-[var(--chip-bg)] p-1">
        {TABS.map(({ id, label, icon: Icon }) => (
          <button
            key={id}
            onClick={() => setSelectedTab(id)}
            className={cn(
              'inline-flex items-center gap-2 rounded-xl px-4 py-2 text-sm font-medium transition-all',
              activeTab === id
                ? 'bg-[var(--accent)] text-white shadow-sm'
                : 'text-[var(--text-secondary)] hover:text-[var(--text-primary)] hover:bg-[var(--bg-hover)]'
            )}
          >
            <Icon className="h-3.5 w-3.5" />
            {label}
          </button>
        ))}
      </div>
      )}

      <div className="space-y-4">
        {activeTab === 'register' && (
          <div className="rounded-lg border border-[var(--accent-edge)] bg-[var(--accent-soft)] px-4 py-3 text-sm text-[var(--text-secondary)]">
            普通使用者只需要理解两件事：注册身份选“系统邮箱”还是“第三方账号”，执行方式选“协议模式 / 后台浏览器自动 / 可视浏览器自动”。这里的配置只是设置默认值。
          </div>
        )}
        {currentProviderTab && renderProviderPanel(currentProviderTab)}
        {!currentProviderTab && sections.map(({ section, desc, items }) => (
          <div key={section} className="rounded-xl border border-[var(--border)] bg-[var(--bg-card)] p-5">
            <div className="mb-4">
              <h3 className="text-sm font-semibold text-[var(--text-primary)]">{section}</h3>
              {desc && <p className="text-xs text-[var(--text-muted)] mt-0.5">{desc}</p>}
            </div>
            {items.map(field => (
              <Field key={field.key} field={field} form={form} setForm={setForm}
                showSecret={showSecret} setShowSecret={setShowSecret}
                selectOptions={getSelectOptions(field.key)} />
            ))}
          </div>
        ))}
        {!currentProviderTab && (
          <Button onClick={save} disabled={saving} className="w-full">
            <Save className="h-4 w-4 mr-2" />
            {saved ? '已保存 ✓' : saving ? '保存中...' : '保存配置'}
          </Button>
        )}
      </div>
      {providerDialog.providerType && dialogItem && (
        <ProviderDetailModal
          title={PROVIDER_META[providerDialog.providerType].detailTitle}
          item={dialogItem}
          readOnly={providerDialog.readOnly}
          saving={providerSaving[`${providerDialog.providerType}:${dialogItem.provider_key}`]}
          saved={providerSaved[`${providerDialog.providerType}:${dialogItem.provider_key}`]}
          showSecret={showSecret}
          setShowSecret={setShowSecret}
          onClose={() => setProviderDialog({ providerType: null, providerKey: '', readOnly: false })}
          onEdit={() => setProviderDialog(current => ({ ...current, readOnly: false }))}
          onChangeName={(value: string) => updateProviderSetting(providerDialog.providerType as ProviderType, dialogItem.provider_key, item => ({ ...item, display_name: value }))}
          onChangeField={(field, value) => updateProviderSettingField(providerDialog.providerType as ProviderType, dialogItem.provider_key, field, value)}
          onSave={() => saveProviderSetting(providerDialog.providerType as ProviderType, dialogItem)}
        />
      )}
      {providerAddDialog && (
        <AddProviderModal
          title={PROVIDER_META[providerAddDialog].addTitle}
          subtitle={PROVIDER_META[providerAddDialog].addDialogHint}
          providers={addCandidates}
          selectedKey={selectedProviderKey}
          creating={Boolean(selectedProviderKey && providerCreating[`${providerAddDialog}:${selectedProviderKey}`])}
          onSelect={(value: string) => setNewProviderKey(current => ({ ...current, [providerAddDialog]: value }))}
          onClose={() => setProviderAddDialog(null)}
          onCreate={(providerKey: string) => createProviderSetting(providerAddDialog, providerKey)}
        />
      )}
      {providerCreateDialog && (
        <CreateProviderDefinitionModal
          title={PROVIDER_META[providerCreateDialog].createTitle}
          providerType={providerCreateDialog}
          drivers={providerDrivers[providerCreateDialog]}
          form={providerDefinitionForm[providerCreateDialog]}
          creating={Boolean(providerDefinitionCreating[`${providerCreateDialog}:${providerDefinitionForm[providerCreateDialog].provider_key || 'new'}`])}
          showSecret={showSecret}
          setShowSecret={setShowSecret}
          onChange={(key, value) => updateProviderDefinitionForm(providerCreateDialog, key, value)}
          onClose={() => setProviderCreateDialog(null)}
          onCreate={() => createProviderDefinitionAndSetting(providerCreateDialog)}
        />
      )}
    </div>
  )
}
