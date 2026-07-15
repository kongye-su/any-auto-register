import { useState } from 'react'
import { createPortal } from 'react-dom'
import { Download, X } from 'lucide-react'

import { Button } from '@/components/ui/button'
import {
  buildGrokExportRequest,
  GROK_EXPORT_MODES,
  type GrokExportFilters,
  type GrokExportMode,
} from '@/lib/grok-export'
import { apiDownload, apiFetch, triggerBrowserDownload } from '@/lib/utils'

type GrokExportModalProps = {
  total: number
  selectedIds: number[]
  filters: GrokExportFilters
  onClose: () => void
}

export function GrokExportModal({
  total,
  selectedIds,
  filters,
  onClose,
}: GrokExportModalProps) {
  const [mode, setMode] = useState<GrokExportMode>('grok')
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')

  const hasSelection = selectedIds.length > 0
  const targetCount = hasSelection ? selectedIds.length : total
  const selectedMode = GROK_EXPORT_MODES.find((option) => option.value === mode)

  const startExport = async () => {
    setLoading(true)
    setError('')
    const request = buildGrokExportRequest(selectedIds, filters)
    try {
      if (mode === 'grok-cpa') {
        const manifest = await apiFetch('/accounts/export/grok-cpa', {
          method: 'POST',
          body: JSON.stringify(request),
        })
        const files = Array.isArray(manifest?.files) ? manifest.files : []
        if (files.length === 0) throw new Error('没有可导出的 CPA 文件')
        for (const file of files) {
          const filename = String(file?.filename || '').trim()
          const content = String(file?.content || '')
          if (!filename) continue
          triggerBrowserDownload(
            new Blob([content], { type: 'application/json;charset=utf-8' }),
            filename,
          )
        }
      } else {
        const { blob, filename } = await apiDownload(`/accounts/export/${mode}`, {
          method: 'POST',
          body: JSON.stringify(request),
        })
        triggerBrowserDownload(blob, filename)
      }
      onClose()
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : '导出失败')
    } finally {
      setLoading(false)
    }
  }

  const dialog = (
    <div className="dialog-backdrop" onClick={!loading ? onClose : undefined}>
      <div
        className="dialog-panel dialog-panel-md flex flex-col"
        onClick={(event) => event.stopPropagation()}
      >
        <div className="flex items-center justify-between border-b border-[var(--border)] px-6 py-4">
          <div>
            <h2 className="text-base font-semibold text-[var(--text-primary)]">导出 Grok 账号</h2>
            <p className="mt-1 text-xs text-[var(--text-muted)]">
              {hasSelection ? `将导出已选择的 ${targetCount} 个账号` : `将导出当前筛选结果中的 ${targetCount} 个账号`}
            </p>
          </div>
          <button
            type="button"
            onClick={onClose}
            disabled={loading}
            className="text-[var(--text-muted)] hover:text-[var(--text-primary)] disabled:opacity-50"
            aria-label="关闭 Grok 导出窗口"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <div className="flex flex-col gap-5 overflow-y-auto px-6 py-4">
          <section>
            <div className="text-xs uppercase tracking-[0.16em] text-[var(--text-muted)]">Step 1</div>
            <div className="mt-1 text-sm font-semibold text-[var(--text-primary)]">选择导出模式</div>
            <div className="mt-3 grid gap-3 md:grid-cols-2">
              {GROK_EXPORT_MODES.map((option) => {
                const active = mode === option.value
                return (
                  <button
                    key={option.value}
                    type="button"
                    disabled={loading}
                    onClick={() => setMode(option.value)}
                    className={`rounded-xl border px-4 py-3 text-left transition-colors disabled:opacity-50 ${
                      active
                        ? 'border-[var(--accent)] bg-[var(--accent-soft)]'
                        : 'border-[var(--border)] bg-[var(--bg-pane)]/45 hover:border-[var(--accent)]/60'
                    }`}
                  >
                    <div className="flex items-center gap-2 text-sm font-medium text-[var(--text-primary)]">
                      <Download className="h-4 w-4" />
                      {option.label}
                    </div>
                    <div className="mt-1 text-xs leading-5 text-[var(--text-muted)]">{option.description}</div>
                  </button>
                )
              })}
            </div>
          </section>

          <div className="rounded-xl border border-[var(--border)] bg-[var(--bg-hover)] px-4 py-3 text-xs text-[var(--text-secondary)]">
            <div>导出范围：<span className="text-[var(--text-primary)]">{hasSelection ? `${targetCount} 个已选账号` : `${targetCount} 个筛选结果`}</span></div>
            <div className="mt-1">导出模式：<span className="text-[var(--text-primary)]">{selectedMode?.label || '-'}</span></div>
            {mode === 'grok-cpa' ? (
              <div className="mt-2 text-amber-400">CPA 模式要求每个账号都已完成 OAuth 认证，并会下载多个 JSON 文件。</div>
            ) : null}
          </div>

          {error ? (
            <div className="rounded-xl border border-red-400/35 bg-red-500/10 px-4 py-3 text-sm text-red-200">
              {error}
            </div>
          ) : null}

          <Button onClick={startExport} disabled={loading || targetCount === 0} className="w-full">
            <Download className="mr-2 h-4 w-4" />
            {loading ? '导出中...' : '开始导出'}
          </Button>
        </div>

        <div className="flex justify-end border-t border-[var(--border)] px-6 py-3">
          <Button variant="outline" size="sm" onClick={onClose} disabled={loading}>
            取消
          </Button>
        </div>
      </div>
    </div>
  )

  return typeof document !== 'undefined' ? createPortal(dialog, document.body) : dialog
}
