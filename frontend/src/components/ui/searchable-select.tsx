import { useEffect, useId, useLayoutEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { Check, ChevronDown, Search } from 'lucide-react'

type Props = {
  value: string
  options: Array<{ value: string; label: string }>
  placeholder?: string
  ariaLabel?: string
  disabled?: boolean
  onChange: (value: string) => void
}

export function SearchableSelect({ value, options, placeholder, ariaLabel = '选项', disabled, onChange }: Props) {
  const [open, setOpen] = useState(false)
  const [search, setSearch] = useState('')
  const [activeIndex, setActiveIndex] = useState(0)
  const [position, setPosition] = useState({ left: 0, top: 0, width: 0, height: 320 })
  const triggerRef = useRef<HTMLButtonElement>(null)
  const menuRef = useRef<HTMLDivElement>(null)
  const inputRef = useRef<HTMLInputElement>(null)
  const listId = useId()
  const query = search.trim().toLowerCase()
  const filtered = options.filter(option => `${option.label} ${option.value}`.toLowerCase().includes(query))
  const selectedLabel = options.find(option => option.value === value)?.label || value

  const close = () => { setOpen(false); triggerRef.current?.focus() }
  const select = (nextValue: string) => { onChange(nextValue); close() }

  useLayoutEffect(() => {
    if (!open) return
    const updatePosition = () => {
      const rect = triggerRef.current?.getBoundingClientRect()
      if (!rect) return
      const below = window.innerHeight - rect.bottom - 12
      const above = rect.top - 12
      const upwards = below < 220 && above > below
      const height = Math.min(320, upwards ? above : below)
      setPosition({ left: rect.left, top: upwards ? rect.top - height - 4 : rect.bottom + 4, width: rect.width, height })
    }
    updatePosition()
    inputRef.current?.focus()
    window.addEventListener('resize', updatePosition)
    window.addEventListener('scroll', updatePosition, true)
    return () => {
      window.removeEventListener('resize', updatePosition)
      window.removeEventListener('scroll', updatePosition, true)
    }
  }, [open])

  useEffect(() => {
    if (!open) return
    const handleOutside = (event: MouseEvent) => {
      const target = event.target as Node
      if (!triggerRef.current?.contains(target) && !menuRef.current?.contains(target)) setOpen(false)
    }
    document.addEventListener('mousedown', handleOutside)
    return () => document.removeEventListener('mousedown', handleOutside)
  }, [open])

  useEffect(() => {
    if (open) menuRef.current?.querySelector(`#${CSS.escape(`${listId}-${activeIndex}`)}`)?.scrollIntoView({ block: 'nearest' })
  }, [activeIndex, listId, open])

  return (
    <>
      <button
        ref={triggerRef}
        type="button"
        role="combobox"
        aria-label={ariaLabel}
        aria-expanded={open}
        aria-haspopup="listbox"
        aria-controls={listId}
        disabled={disabled}
        onClick={() => { setOpen(!open); setSearch(''); setActiveIndex(0) }}
        className="control-surface flex w-full items-center justify-between gap-2 text-left disabled:opacity-70"
      >
        <span className={`truncate ${selectedLabel ? 'text-[var(--text-primary)]' : 'text-[var(--text-muted)]'}`}>
          {selectedLabel || placeholder || '请选择...'}
        </span>
        <ChevronDown className="h-4 w-4 shrink-0 text-[var(--text-muted)]" />
      </button>
      {open && createPortal(
        <div
          ref={menuRef}
          style={{ left: position.left, top: position.top, width: position.width, maxHeight: position.height }}
          className="fixed z-[100] flex flex-col rounded-lg border border-[var(--border)] bg-[var(--bg-pane)] text-sm shadow-xl"
          onKeyDown={event => {
            if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
              event.preventDefault()
              const delta = event.key === 'ArrowDown' ? 1 : -1
              setActiveIndex(index => Math.max(0, Math.min(filtered.length - 1, index + delta)))
            } else if (event.key === 'Enter') {
              event.preventDefault()
              if (filtered[activeIndex]) select(filtered[activeIndex].value)
            } else if (event.key === 'Escape') {
              event.stopPropagation()
              close()
            } else if (event.key === 'Tab') {
              setOpen(false)
            }
          }}
        >
          <div className="shrink-0 border-b border-[var(--border)] p-2">
            <div className="relative">
              <Search className="absolute left-2.5 top-2 h-4 w-4 text-[var(--text-muted)]" />
              <input
                ref={inputRef}
                aria-label={`搜索${ariaLabel}`}
                aria-controls={listId}
                aria-activedescendant={filtered[activeIndex] ? `${listId}-${activeIndex}` : undefined}
                value={search}
                onChange={event => { setSearch(event.target.value); setActiveIndex(0) }}
                placeholder={`搜索${ariaLabel}...`}
                className="w-full rounded-md border border-[var(--border)] bg-[var(--bg-base)] py-1.5 pl-9 pr-3 text-[var(--text-primary)] outline-none focus:ring-1 focus:ring-[var(--accent)]"
              />
            </div>
          </div>
          <div id={listId} role="listbox" aria-label={ariaLabel} className="min-h-0 overflow-y-auto py-1">
            {filtered.length === 0 ? <div className="px-3 py-2 text-[var(--text-muted)]">无匹配结果</div> : filtered.map((option, index) => (
              <button
                key={option.value}
                id={`${listId}-${index}`}
                type="button"
                role="option"
                aria-selected={option.value === value}
                tabIndex={-1}
                onMouseEnter={() => setActiveIndex(index)}
                onClick={() => select(option.value)}
                className={`flex w-full items-center justify-between gap-2 px-3 py-2 text-left text-[var(--text-primary)] ${index === activeIndex ? 'bg-[var(--chip-bg)]' : ''}`}
              >
                <span>{option.label}</span>
                {option.value === value && <Check className="h-4 w-4 shrink-0 text-[var(--accent)]" />}
              </button>
            ))}
          </div>
        </div>, document.body,
      )}
    </>
  )
}
