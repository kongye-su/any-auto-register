import { useEffect, useState } from 'react'
import { apiFetch, cn } from '@/lib/utils'
import { Button } from '@/components/ui/button'
import { RefreshCw, CheckCircle, XCircle } from 'lucide-react'
import Settings from '@/pages/Settings'

const lifecycleLabels = {
  enabled: '启用生命周期守护',
  warning: '试用过期预警',
  check: '账号有效性检测',
  refresh: 'Token 续期',
  cpa_sync: 'CPA 同步',
}
type LifecycleSwitch = keyof typeof lifecycleLabels
type LifecycleSettings = Record<LifecycleSwitch, boolean>
type SolverStatus = { running: boolean; autostart: boolean }

function SettingSwitch({ label, checked, disabled, onChange }: {
  label: string
  checked: boolean
  disabled: boolean
  onChange: (checked: boolean) => void
}) {
  return (
    <label className="flex items-center justify-between gap-4 py-2 text-sm text-[var(--text-primary)]">
      {label}
      <input
        type="checkbox"
        role="switch"
        className="h-4 w-4 cursor-pointer accent-[var(--accent)] disabled:cursor-default disabled:opacity-50"
        checked={checked}
        disabled={disabled}
        onChange={event => onChange(event.target.checked)}
      />
    </label>
  )
}

function LifecyclePanel() {
  const [settings, setSettings] = useState<LifecycleSettings | null>(null)
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState('')

  useEffect(() => {
    let active = true
    void apiFetch('/lifecycle/settings').then(value => {
      if (active) setSettings(value)
    }, () => {
      if (active) setError('无法读取生命周期配置')
    })
    return () => { active = false }
  }, [])

  const update = async (key: LifecycleSwitch, checked: boolean) => {
    setSaving(true)
    setError('')
    try {
      setSettings(await apiFetch('/lifecycle/settings', {
        method: 'PATCH', body: JSON.stringify({ [key]: checked }),
      }))
    } catch {
      setError('无法保存生命周期配置')
    } finally {
      setSaving(false)
    }
  }

  return (
    <section>
      <h2 className="mb-2 text-base font-semibold text-[var(--text-primary)]">生命周期守护</h2>
      {settings && (Object.keys(lifecycleLabels) as LifecycleSwitch[]).map(key => (
        <SettingSwitch
          key={key}
          label={lifecycleLabels[key]}
          checked={settings[key]}
          disabled={saving || (key !== 'enabled' && !settings.enabled)}
          onChange={checked => { void update(key, checked) }}
        />
      ))}
      {!settings && !error && <p role="status" className="text-sm text-[var(--text-muted)]">正在读取配置</p>}
      {error && <p role="alert" className="mt-2 text-sm text-red-400">{error}</p>}
    </section>
  )
}

function SolverPanel() {
  const [status, setStatus] = useState<SolverStatus | null>(null)
  const [saving, setSaving] = useState(false)
  const [restarting, setRestarting] = useState(false)
  const [error, setError] = useState('')

  const restartSolver = async () => {
    setRestarting(true)
    setError('')
    try {
      await apiFetch('/system/solver/restarts', { method: 'POST' })
    } catch {
      setError('无法重启 Solver')
      setRestarting(false)
    }
  }

  const updateAutostart = async (autostart: boolean) => {
    setSaving(true)
    setError('')
    try {
      await apiFetch('/system/solver', { method: 'PATCH', body: JSON.stringify({ autostart }) })
      setStatus(current => current && { ...current, autostart })
    } catch {
      setError('无法保存 Solver 自启配置')
    } finally {
      setSaving(false)
    }
  }

  useEffect(() => {
    let active = true
    void apiFetch('/system/solver').then(value => {
      if (active) setStatus(value)
    }, () => {
      if (active) setError('无法读取 Solver 状态')
    })
    return () => { active = false }
  }, [])

  useEffect(() => {
    if (!restarting) return
    let active = true
    let timer: ReturnType<typeof setTimeout>
    const deadline = Date.now() + 30_000
    const poll = async () => {
      try {
        const value: SolverStatus = await apiFetch('/system/solver')
        if (!active) return
        setStatus(value)
        if (value.running || Date.now() >= deadline) {
          setRestarting(false)
        } else {
          timer = setTimeout(() => { void poll() }, 2000)
        }
      } catch {
        if (!active) return
        setError('无法读取 Solver 状态')
        setRestarting(false)
      }
    }
    timer = setTimeout(() => { void poll() }, 2000)
    return () => { active = false; clearTimeout(timer) }
  }, [restarting])

  const solverRunning = status?.running
  const solverLabel = restarting ? '启动中' : !status ? '状态未知' : solverRunning ? '运行中' : '未运行'

  return (
    <section>
      <h2 className="text-base font-semibold text-[var(--text-primary)]">Turnstile 求解器</h2>
      <div className="mt-2">
        <SettingSwitch
          label="应用启动时启动本地 Solver"
          checked={status?.autostart ?? false}
          disabled={!status || saving || restarting}
          onChange={checked => { void updateAutostart(checked) }}
        />
        <p className="text-sm text-[var(--text-muted)]">自启设置在下次应用启动时生效。</p>
      </div>
      <div className="mt-4 flex items-center gap-4">
        <div className="flex items-center gap-2">
          {restarting ? (
            <RefreshCw className="h-4 w-4 animate-spin text-[var(--text-muted)]" />
          ) : solverRunning ? (
            <CheckCircle className="h-4 w-4 text-emerald-400" />
          ) : (
            <XCircle className="h-4 w-4 text-red-400" />
          )}
          <span
            className={cn(
              'text-sm font-medium',
              solverRunning ? 'text-emerald-400' : 'text-[var(--text-secondary)]'
            )}
          >
            {solverLabel}
          </span>
        </div>
        <Button variant="outline" size="sm" disabled={restarting || saving} onClick={restartSolver}>
          <RefreshCw className="mr-1.5 h-3.5 w-3.5" />
          重启 Solver
        </Button>
      </div>
      {error && <p role="alert" className="mt-2 text-sm text-red-400">{error}</p>}
    </section>
  )
}

export default function AdvancedSettings() {
  return (
    <div className="space-y-8">
      <LifecyclePanel />
      <div className="border-t border-[var(--border)]" />
      <SolverPanel />
      <div className="border-t border-[var(--border)]" />
      <section>
        <h2 className="mb-4 text-base font-semibold text-[var(--text-primary)]">代理服务</h2>
        <Settings embedded defaultTab="proxy" />
      </section>
    </div>
  )
}
