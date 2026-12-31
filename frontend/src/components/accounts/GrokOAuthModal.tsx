import { useState } from 'react'
import { createPortal } from 'react-dom'
import { KeyRound, Network, RefreshCw, ShieldCheck, X } from 'lucide-react'

import { TaskLogPanel } from '@/components/tasks/TaskLogPanel'
import { Button } from '@/components/ui/button'
import {
  buildGrokOAuthRequest,
  GROK_OAUTH_TASKS_PATH,
  clampGrokOAuthConcurrency,
  type GrokOAuthMode,
} from '@/lib/grok-oauth'
import { apiFetch } from '@/lib/utils'

type GrokOAuthModalProps = {
  selectedIds: number[]
  total: number
  onClose: () => void
  onDone: () => void
}

const MODE_OPTIONS: Array<{
  value: GrokOAuthMode
  label: string
  description: string
  icon: typeof KeyRound
}> = [
  {
    value: 'authorize',
    label: '首次认证',
    description: '为尚未保存 OAuth Token 的账号完成授权，已有 Token 的账号会跳过。',
    icon: ShieldCheck,
  },
  {
    value: 'refresh',
    label: '刷新认证',
    description: '刷新已过期的 Token；无 Token 时自动执行首次授权，未过期时跳过。',
    icon: RefreshCw,
  },
]

export function GrokOAuthModal({
  selectedIds,
  total,
  onClose,
  onDone,
}: GrokOAuthModalProps) {
  const [mode, setMode] = useState<GrokOAuthMode>('authorize')
  const [useProxy, setUseProxy] = useState(false)
  const [concurrency, setConcurrency] = useState(1)
  const [taskId, setTaskId] = useState<string | null>(null)
  const [starting, setStarting] = useState(false)
  const [done, setDone] = useState(false)
  const [error, setError] = useState('')

  const hasSelection = selectedIds.length > 0
  const targetCount = hasSelection ? selectedIds.length : total

  const start = async () => {
    setStarting(true)
    setError('')
    try {
      const task = await apiFetch(GROK_OAUTH_TASKS_PATH, {
        method: 'POST',
        body: JSON.stringify(buildGrokOAuthRequest(selectedIds, {
          mode,
          concurrency,
          useProxy,
        })),
      })
      if (!task?.task_id) throw new Error('OAuth 任务创建失败')
      setTaskId(task.task_id)
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'OAuth 任务创建失败')
    } finally {
      setStarting(false)
    }
  }

  const dialog = (
    <div className="dialog-backdrop" onClick={!taskId ? onClose : undefined}>
      <div
        className="dialog-panel dialog-panel-md flex flex-col"
        onClick={(event) => event.stopPropagation()}
        style={{ maxHeight: '88vh' }}
      >
        <div className="flex items-center justify-between border-b border-[var(--border)] px-6 py-4">
          <div>
            <h2 className="text-base font-semibold text-[var(--text-primary)]">Grok OAuth 认证</h2>
            <p className="mt-1 text-xs text-[var(--text-muted)]">
              {hasSelection ? `将处理已选择的 ${targetCount} 个账号` : '未选择账号，将处理全部 Grok 账号'}
            </p>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="text-[var(--text-muted)] hover:text-[var(--text-primary)]"
            aria-label="关闭 OAuth 认证窗口"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <div className="flex flex-1 flex-col gap-5 overflow-y-auto px-6 py-4">
          {!taskId ? (
            <>
              <section>
                <div className="text-xs uppercase tracking-[0.16em] text-[var(--text-muted)]">Step 1</div>
                <div className="mt-1 text-sm font-semibold text-[var(--text-primary)]">选择认证模式</div>
                <div className="mt-3 grid gap-3 md:grid-cols-2">
                  {MODE_OPTIONS.map((option) => {
                    const active = mode === option.value
                    const Icon = option.icon
                    return (
                      <button
                        key={option.value}
                        type="button"
                        onClick={() => setMode(option.value)}
                        className={`rounded-xl border px-4 py-3 text-left transition-colors ${
                          active
                            ? 'border-[var(--accent)] bg-[var(--accent-soft)]'
                            : 'border-[var(--border)] bg-[var(--bg-pane)]/45 hover:border-[var(--accent)]/60'
                        }`}
                      >
                        <div className="flex items-center gap-2 text-sm font-medium text-[var(--text-primary)]">
                          <Icon className="h-4 w-4" />
                          {option.label}
                        </div>
                        <div className="mt-1 text-xs leading-5 text-[var(--text-muted)]">{option.description}</div>
                      </button>
                    )
                  })}
                </div>
              </section>

              <section>
                <div className="text-xs uppercase tracking-[0.16em] text-[var(--text-muted)]">Step 2</div>
                <div className="mt-1 text-sm font-semibold text-[var(--text-primary)]">配置执行方式</div>
                <div className="mt-3 grid gap-3 md:grid-cols-2">
                  <button
                    type="button"
                    role="switch"
                    aria-checked={useProxy}
                    onClick={() => setUseProxy((value) => !value)}
                    className={`rounded-xl border px-4 py-3 text-left transition-colors ${
                      useProxy
                        ? 'border-[var(--accent)] bg-[var(--accent-soft)]'
                        : 'border-[var(--border)] bg-[var(--bg-pane)]/45 hover:border-[var(--accent)]/60'
                    }`}
                  >
                    <div className="flex items-center justify-between gap-3">
                      <div className="flex items-center gap-2 text-sm font-medium text-[var(--text-primary)]">
                        <Network className="h-4 w-4" />
                        使用代理池
                      </div>
                      <span className={`relative h-5 w-9 rounded-full transition-colors ${useProxy ? 'bg-[var(--accent)]' : 'bg-[var(--chip-bg)] ring-1 ring-[var(--border)]'}`}>
                        <span className={`absolute top-0.5 h-4 w-4 rounded-full bg-white transition-transform ${useProxy ? 'translate-x-[18px]' : 'translate-x-0.5'}`} />
                      </span>
                    </div>
                    <div className="mt-1 text-xs leading-5 text-[var(--text-muted)]">
                      开启后，每个账号从现有代理池轮询取一个代理；代理池为空时该账号会失败。
                    </div>
                  </button>

                  <div className="rounded-xl border border-[var(--border)] bg-[var(--bg-pane)]/45 px-4 py-3">
                    <label htmlFor="grok-oauth-concurrency" className="text-sm font-medium text-[var(--text-primary)]">
                      线程数
                    </label>
                    <div className="mt-2 flex items-center gap-3">
                      <input
                        id="grok-oauth-concurrency"
                        type="number"
                        min={1}
                        max={5}
                        value={concurrency}
                        onChange={(event) => setConcurrency(clampGrokOAuthConcurrency(Number(event.target.value)))}
                        className="control-surface control-surface-compact w-24 text-center"
                      />
                      <span className="text-xs leading-5 text-[var(--text-muted)]">最多 5 个账号并行认证</span>
                    </div>
                  </div>
                </div>
              </section>

              <div className="rounded-xl border border-[var(--border)] bg-[var(--bg-hover)] px-4 py-3 text-xs text-[var(--text-secondary)]">
                <div>认证范围：<span className="text-[var(--text-primary)]">{hasSelection ? `${targetCount} 个已选账号` : '全部 Grok 账号'}</span></div>
                <div className="mt-1">认证模式：<span className="text-[var(--text-primary)]">{mode === 'authorize' ? '首次认证' : '刷新认证'}</span></div>
                <div className="mt-1">执行配置：<span className="text-[var(--text-primary)]">{concurrency} 个线程 · {useProxy ? '使用代理池' : '直连'}</span></div>
              </div>

              {error ? (
                <div className="rounded-xl border border-red-400/35 bg-red-500/10 px-4 py-3 text-sm text-red-200">
                  {error}
                </div>
              ) : null}

              <Button onClick={start} disabled={starting || targetCount === 0} className="w-full">
                <KeyRound className="mr-2 h-4 w-4" />
                {starting ? '启动中...' : '开始 OAuth 认证'}
              </Button>
            </>
          ) : (
            <TaskLogPanel
              taskId={taskId}
              onDone={() => {
                setDone(true)
                onDone()
              }}
            />
          )}
        </div>

        <div className="flex justify-end border-t border-[var(--border)] px-6 py-3">
          <Button variant="outline" size="sm" onClick={onClose}>
            {done ? '关闭' : taskId ? '后台运行' : '取消'}
          </Button>
        </div>
      </div>
    </div>
  )

  return typeof document !== 'undefined' ? createPortal(dialog, document.body) : dialog
}
