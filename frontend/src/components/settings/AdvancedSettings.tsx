import { useEffect, useState } from 'react'
import { apiFetch } from '@/lib/utils'
import { cn } from '@/lib/utils'
import { Button } from '@/components/ui/button'
import { RefreshCw, CheckCircle, XCircle } from 'lucide-react'
import Settings from '@/pages/Settings'

async function getSolverRunning() {
  const status: { running: boolean } = await apiFetch('/solver/status')
  return status.running
}

function SolverPanel() {
  const [solverRunning, setSolverRunning] = useState<boolean | null>(null)

  const restartSolver = async () => {
    await apiFetch('/solver/restart', { method: 'POST' })
    setSolverRunning(null)
    setTimeout(() => {
      void getSolverRunning().then(setSolverRunning, () => setSolverRunning(false))
    }, 4000)
  }

  useEffect(() => {
    let active = true
    void getSolverRunning().then(running => {
      if (active) setSolverRunning(running)
    }, () => {
      if (active) setSolverRunning(false)
    })
    return () => { active = false }
  }, [])

  const solverLabel = solverRunning === null ? '检测中' : solverRunning ? '运行中' : '未运行'

  return (
    <section>
      <h2 className="text-base font-semibold text-[var(--text-primary)]">Turnstile 求解器</h2>
      <p className="mt-1 text-sm text-[var(--text-muted)]">本地 Turnstile 验证码求解服务状态。</p>
      <div className="mt-4 flex items-center gap-4">
        <div className="flex items-center gap-2">
          {solverRunning === null ? (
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
        <Button variant="outline" size="sm" onClick={restartSolver}>
          <RefreshCw className="mr-1.5 h-3.5 w-3.5" />
          重启 Solver
        </Button>
      </div>
    </section>
  )
}

export default function AdvancedSettings() {
  return (
    <div className="space-y-8">
      <SolverPanel />
      <div className="border-t border-[var(--border)]" />
      <section>
        <h2 className="mb-4 text-base font-semibold text-[var(--text-primary)]">代理服务</h2>
        <Settings embedded defaultTab="proxy" />
      </section>
    </div>
  )
}
