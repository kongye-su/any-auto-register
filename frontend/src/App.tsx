import { BrowserRouter, NavLink, Route, Routes, useLocation, useNavigate } from 'react-router-dom'
import { useEffect, useState } from 'react'
import { getPlatforms } from '@/lib/app-data'
import { API, apiFetch, type AuthState, checkAuthState, clearLegacyAuthToken, cn } from '@/lib/utils'
import Dashboard from '@/pages/Dashboard'
import Accounts from '@/pages/Accounts'
import Register from '@/pages/Register'
import SettingsPage from '@/pages/SettingsPage'
import TaskHistory from '@/pages/TaskHistory'
import ApiKeys from '@/pages/ApiKeys'
import ApiLogs from '@/pages/ApiLogs'
import ProviderWorkbench from '@/pages/ProviderWorkbench'
import UpdateBanner from '@/components/UpdateBanner'
import {
  ChevronRight,
  History,
  KeyRound,
  LayoutDashboard,
  LogOut,
  Moon,
  ScrollText,
  Settings as SettingsIcon,
  Sun,
  Monitor,
  Users,
  Wrench,
  PanelLeftClose,
  PanelLeft,
  type LucideIcon,
} from 'lucide-react'

/* ------------------------------------------------------------------ */
/*  Sidebar                                                            */
/* ------------------------------------------------------------------ */

type NavItem = { path: string; label: string; icon: LucideIcon; exact?: boolean }

const NAV_ITEMS: NavItem[] = [
  { path: '/', label: '总览', icon: LayoutDashboard, exact: true },
  { path: '/history', label: '任务', icon: History },
  { path: '/keys', label: 'API 密钥', icon: KeyRound },
  { path: '/logs', label: 'API 日志', icon: ScrollText },
  { path: '/workbench', label: '服务工作台', icon: Wrench },
]

function Sidebar({
  theme,
  toggleTheme,
  collapsed,
  setCollapsed,
  onLogout,
}: {
  theme: string
  toggleTheme: () => void
  collapsed: boolean
  setCollapsed: (v: boolean) => void
  onLogout?: () => void
}) {
  const location = useLocation()
  const navigate = useNavigate()
  const isAccounts = location.pathname.startsWith('/accounts')
  const [platforms, setPlatforms] = useState<{ key: string; label: string }[]>([])
  const [accountMenu, setAccountMenu] = useState({ pathname: location.pathname, open: isAccounts })
  const accountsOpen = accountMenu.open || (isAccounts && accountMenu.pathname !== location.pathname)
  if (accountMenu.pathname !== location.pathname) {
    setAccountMenu({ pathname: location.pathname, open: accountsOpen })
  }

  useEffect(() => {
    getPlatforms()
      .then(data => setPlatforms(data.map(p => ({ key: p.name, label: p.display_name }))))
      .catch(() => setPlatforms([]))
  }, [])

  const isSettings = location.pathname === '/settings'

  const navLinkClass = (active: boolean) =>
    cn(
      'group flex items-center gap-3 rounded-lg px-3 py-2 text-[13px] font-medium transition-colors',
      active
        ? 'bg-[var(--accent-soft)] text-[var(--text-primary)]'
        : 'text-[var(--text-secondary)] hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)]',
      collapsed && 'justify-center px-0'
    )

  const iconClass = (active: boolean) =>
    cn('h-[18px] w-[18px] shrink-0', active ? 'text-[var(--accent)]' : 'text-[var(--text-muted)] group-hover:text-[var(--text-secondary)]')

  return (
    <aside
      className={cn(
        'flex h-full min-h-0 shrink-0 flex-col border-r border-[var(--border)] bg-[var(--bg-surface)] transition-[width] duration-200',
        collapsed ? 'w-16' : 'w-[220px]'
      )}
    >
      {/* Header */}
      <div className={cn('flex h-12 shrink-0 items-center border-b border-[var(--border)] px-3', collapsed && 'justify-center')}>
        {!collapsed && (
          <div className="flex items-center gap-2.5 min-w-0 flex-1">
            <div className="flex h-7 w-7 shrink-0 items-center justify-center rounded-lg bg-[var(--accent)] text-[11px] font-bold text-white">
              A
            </div>
            <span className="truncate text-sm font-semibold text-[var(--text-primary)]">Auto Register</span>
          </div>
        )}
        {collapsed && (
          <div className="flex h-7 w-7 items-center justify-center rounded-lg bg-[var(--accent)] text-[11px] font-bold text-white">
            A
          </div>
        )}
      </div>

      {/* Nav */}
      <nav className="flex-1 overflow-y-auto px-2 py-3 space-y-0.5">
        {NAV_ITEMS.map(({ path, label, icon: Icon, exact }) => {
          const active = exact ? location.pathname === path : location.pathname.startsWith(path)
          return (
            <NavLink key={path} to={path} end={exact} className={navLinkClass(active)} title={collapsed ? label : undefined}>
              <Icon className={iconClass(active)} />
              {!collapsed && <span>{label}</span>}
            </NavLink>
          )
        })}

        {/* Accounts with sub-items */}
        <div>
          <button
            onClick={() => {
              if (collapsed) {
                navigate('/accounts')
              } else {
                setAccountMenu({ pathname: location.pathname, open: !accountsOpen })
              }
            }}
            className={cn(navLinkClass(isAccounts), 'w-full')}
            title={collapsed ? '账号' : undefined}
          >
            <Users className={iconClass(isAccounts)} />
            {!collapsed && (
              <>
                <span className="flex-1 text-left">账号</span>
                <ChevronRight className={cn('h-3 w-3 text-[var(--text-muted)] transition-transform duration-150', accountsOpen && 'rotate-90')} />
              </>
            )}
          </button>
          {!collapsed && accountsOpen && (
            <div className="ml-[21px] mt-0.5 space-y-px border-l border-[var(--border)] pl-3">
              {platforms.map((p) => (
                <NavLink
                  key={p.key}
                  to={`/accounts/${p.key}`}
                  className={({ isActive }) =>
                    cn(
                      'block rounded-md px-2.5 py-1.5 text-[13px] transition-colors',
                      isActive
                        ? 'text-[var(--text-primary)] font-medium bg-[var(--bg-hover)]'
                        : 'text-[var(--text-muted)] hover:text-[var(--text-secondary)] hover:bg-[var(--bg-hover)]'
                    )
                  }
                >
                  {p.label}
                </NavLink>
              ))}
            </div>
          )}
        </div>

        {/* Divider */}
        {!collapsed && <div className="!my-2 mx-1 border-t border-[var(--border)]" />}

        {/* Settings with sub-items */}
        <div>
          <button
            onClick={() => {
              if (collapsed) {
                navigate('/settings')
              } else {
                navigate('/settings')
              }
            }}
            className={cn(navLinkClass(isSettings), 'w-full')}
            title={collapsed ? '设置' : undefined}
          >
            <SettingsIcon className={iconClass(isSettings)} />
            {!collapsed && <span>设置</span>}
          </button>
          {!collapsed && isSettings && (
            <div className="ml-[21px] mt-0.5 space-y-px border-l border-[var(--border)] pl-3">
              {[
                { label: '通用', hash: 'general' },
                { label: '注册策略', hash: 'register' },
                { label: '浏览器', hash: 'browser' },
                { label: '邮箱服务', hash: 'mailbox' },
                { label: '验证服务', hash: 'captcha' },
                { label: '接码服务', hash: 'sms' },
                { label: '视觉服务', hash: 'vision' },
                { label: '代理资源', hash: 'proxies' },
                { label: 'ChatGPT', hash: 'chatgpt' },
                { label: '高级', hash: 'advanced' },
                { label: '关于', hash: 'about' },
              ].map((item) => {
                const params = new URLSearchParams(location.search)
                const currentTab = params.get('tab') || 'general'
                const active = currentTab === item.hash
                return (
                  <NavLink
                    key={item.hash}
                    to={`/settings?tab=${item.hash}`}
                    className={cn(
                      'relative block rounded-md px-2.5 py-1.5 text-[13px] transition-colors',
                      active
                        ? 'text-[var(--accent)] font-medium bg-[var(--accent-soft)]'
                        : 'text-[var(--text-muted)] hover:text-[var(--text-secondary)] hover:bg-[var(--bg-hover)]'
                    )}
                  >
                    {active && <span className="absolute -left-[13.5px] top-1/2 -translate-y-1/2 h-4 w-[2px] rounded-full bg-[var(--accent)]" />}
                    {item.label}
                  </NavLink>
                )
              })}
            </div>
          )}
        </div>
      </nav>

      {/* Footer */}
      <div className={cn('shrink-0 border-t border-[var(--border)] px-2 py-1.5 flex items-center gap-1', collapsed && 'flex-col')}>
        <button
          onClick={toggleTheme}
          className={cn(
            'flex items-center justify-center rounded-md p-2 text-[var(--text-muted)] transition-colors hover:bg-[var(--bg-hover)] hover:text-[var(--text-secondary)]',
          )}
          title={theme === 'light' ? '切换到深色' : theme === 'dark' ? '切换到浅色' : '跟随系统'}
        >
          {theme === 'light' ? <Moon className="h-4 w-4" /> : theme === 'system' ? <Monitor className="h-4 w-4" /> : <Sun className="h-4 w-4" />}
        </button>
        {!collapsed && (
          <span className="flex-1 text-[12px] text-[var(--text-muted)]">
            {theme === 'light' ? '浅色' : theme === 'dark' ? '深色' : '系统'}
          </span>
        )}
        {onLogout && (
          <button
            onClick={onLogout}
            className="flex items-center gap-1.5 rounded-md p-2 text-xs text-[var(--text-muted)] transition-colors hover:bg-[var(--bg-hover)] hover:text-[var(--text-secondary)]"
            title="退出登录"
            aria-label="退出登录"
          >
            <LogOut className="h-4 w-4" />
            {!collapsed && '退出登录'}
          </button>
        )}
        <button
          onClick={() => setCollapsed(!collapsed)}
          className="flex items-center justify-center rounded-md p-2 text-[var(--text-muted)] transition-colors hover:bg-[var(--bg-hover)] hover:text-[var(--text-secondary)]"
          title={collapsed ? '展开侧栏' : '收起侧栏'}
        >
          {collapsed ? <PanelLeft className="h-4 w-4" /> : <PanelLeftClose className="h-4 w-4" />}
        </button>
      </div>
    </aside>
  )
}

/* ------------------------------------------------------------------ */
/*  Shell                                                              */
/* ------------------------------------------------------------------ */

function Shell({
  theme,
  setTheme,
  toggleTheme,
  onLogout,
}: {
  theme: string
  setTheme: (t: string) => void
  toggleTheme: () => void
  onLogout?: () => void
}) {
  const [collapsed, setCollapsed] = useState(() => localStorage.getItem('sidebar-collapsed') === 'true')
  const location = useLocation()
  const isProxySettings =
    location.pathname === '/settings' && new URLSearchParams(location.search).get('tab') === 'proxies'
  const isConstrainedRoute =
    location.pathname.startsWith('/accounts') ||
    location.pathname.startsWith('/history') ||
    isProxySettings

  useEffect(() => {
    localStorage.setItem('sidebar-collapsed', String(collapsed))
  }, [collapsed])

  return (
    <div className="fixed inset-0 flex min-h-0 overflow-hidden bg-[var(--bg-base)]">
      <Sidebar theme={theme} toggleTheme={toggleTheme} collapsed={collapsed} setCollapsed={setCollapsed} onLogout={onLogout} />
      <main className={cn('min-h-0 min-w-0 flex-1', isConstrainedRoute ? 'flex flex-col overflow-hidden' : 'overflow-y-auto')}>
        <div className={cn('w-full px-6 lg:px-8', isConstrainedRoute ? 'flex min-h-0 flex-1 flex-col overflow-hidden py-3' : 'py-6')}>
          <UpdateBanner />
          <div className={cn(isConstrainedRoute ? 'min-h-0 flex-1 overflow-hidden' : undefined)}>
            <Routes>
              <Route path="/" element={<Dashboard />} />
              <Route path="/accounts" element={<Accounts />} />
              <Route path="/accounts/:platform" element={<Accounts />} />
              <Route path="/register" element={<Register />} />
              <Route path="/history" element={<TaskHistory />} />
              <Route path="/keys" element={<ApiKeys />} />
              <Route path="/logs" element={<ApiLogs />} />
              <Route path="/workbench" element={<ProviderWorkbench />} />
              <Route path="/settings" element={<SettingsPage theme={theme} setTheme={setTheme} />} />
            </Routes>
          </div>
        </div>
      </main>
    </div>
  )
}

/* ------------------------------------------------------------------ */
/*  Login                                                              */
/* ------------------------------------------------------------------ */

function LoginScreen({ onLogin, initialError }: { onLogin: () => void; initialError: string }) {
  const [pw, setPw] = useState('')
  const [error, setError] = useState(initialError)
  const [loading, setLoading] = useState(false)

  const submit = async (e: React.FormEvent) => {
    e.preventDefault()
    setLoading(true)
    setError('')
    try {
      const res = await fetch(API + '/auth/session', {
        method: 'POST',
        credentials: 'same-origin',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ password: pw }),
      })
      const data = await res.json().catch(() => ({}))
      if (res.ok && data?.ok === true) {
        clearLegacyAuthToken()
        onLogin()
      } else {
        setError(typeof data?.error === 'string' ? data.error : '登录失败，请重试')
      }
    } catch {
      setError('请求失败')
    } finally {
      setLoading(false)
    }
  }

  return (
    <div className="flex h-screen items-center justify-center bg-[var(--bg-base)]">
      <form onSubmit={submit} className="w-80 space-y-4 rounded-xl border border-[var(--border)] bg-[var(--bg-card)] p-6">
        <div className="flex items-center gap-2.5">
          <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-[var(--accent)] text-sm font-bold text-white">A</div>
          <h1 className="text-base font-semibold text-[var(--text-primary)]">Any Auto Register</h1>
        </div>
        <p className="text-sm text-[var(--text-muted)]">请输入访问密码</p>
        <input
          type="password"
          value={pw}
          onChange={(e) => setPw(e.target.value)}
          placeholder="密码"
          autoFocus
          className="control-surface w-full"
        />
        {error && <p className="text-xs text-red-500">{error}</p>}
        <button
          type="submit"
          disabled={loading || !pw}
          className="w-full rounded-lg bg-[var(--accent)] px-4 py-2.5 text-sm font-medium text-white transition-colors hover:bg-[var(--accent-hover)] disabled:opacity-50"
        >
          {loading ? '验证中...' : '登 录'}
        </button>
      </form>
    </div>
  )
}

/* ------------------------------------------------------------------ */
/*  App root                                                           */
/* ------------------------------------------------------------------ */

export default function App() {
  const [theme, setTheme] = useState(() => localStorage.getItem('theme') || 'dark')
  const [authState, setAuthState] = useState<AuthState>('loading')
  const [logoutError, setLogoutError] = useState('')

  useEffect(() => {
    const applyTheme = () => {
      let effective = theme
      if (theme === 'system') {
        effective = window.matchMedia('(prefers-color-scheme: light)').matches ? 'light' : 'dark'
      }
      document.documentElement.classList.toggle('light', effective === 'light')
    }
    applyTheme()
    localStorage.setItem('theme', theme)
    const mq = window.matchMedia('(prefers-color-scheme: light)')
    const handler = () => { if (theme === 'system') applyTheme() }
    mq.addEventListener('change', handler)
    return () => mq.removeEventListener('change', handler)
  }, [theme])

  useEffect(() => {
    clearLegacyAuthToken()
    let active = true
    checkAuthState().then(state => {
      if (active) setAuthState(state)
    })
    return () => { active = false }
  }, [])

  const logout = async () => {
    setAuthState('loading')
    clearLegacyAuthToken()
    try {
      const data = await apiFetch('/auth/session', { method: 'DELETE' })
      if (data?.ok !== true) throw new Error('Logout failed')
      setLogoutError('')
    } catch {
      setLogoutError('退出请求失败，浏览器会话可能仍然有效。')
    }
    setAuthState('locked')
  }

  const toggleTheme = () =>
    setTheme((c) => (c === 'dark' ? 'light' : c === 'light' ? 'system' : 'dark'))

  if (authState === 'loading') {
    return <div className="flex h-screen items-center justify-center bg-[var(--bg-base)] text-[var(--text-muted)] text-sm">加载中...</div>
  }
  if (authState === 'error') {
    return (
      <div className="flex h-screen items-center justify-center bg-[var(--bg-base)]">
        <div className="w-80 space-y-4 rounded-xl border border-[var(--border)] bg-[var(--bg-card)] p-6">
          <h1 className="text-base font-semibold text-[var(--text-primary)]">无法验证登录状态</h1>
          <p role="alert" className="text-sm text-[var(--text-secondary)]">请检查网络连接或服务状态后重试。</p>
          <button
            className="w-full rounded-lg bg-[var(--accent)] px-4 py-2.5 text-sm font-medium text-white transition-colors hover:bg-[var(--accent-hover)]"
            onClick={() => {
              setAuthState('loading')
              checkAuthState().then(setAuthState)
            }}
          >
            重试
          </button>
        </div>
      </div>
    )
  }
  if (authState === 'locked') {
    return <LoginScreen onLogin={() => setAuthState('authed')} initialError={logoutError} />
  }

  return (
    <BrowserRouter>
      <Shell theme={theme} setTheme={setTheme} toggleTheme={toggleTheme} onLogout={authState === 'authed' ? logout : undefined} />
    </BrowserRouter>
  )
}
