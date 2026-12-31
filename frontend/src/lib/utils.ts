import { type ClassValue, clsx } from 'clsx'
import { twMerge } from 'tailwind-merge'

export function cn(...inputs: ClassValue[]) {
  return twMerge(clsx(inputs))
}

export const API = import.meta.env?.VITE_API_BASE || '/api'
export const API_BASE = API

export function clearLegacyAuthToken() {
  try {
    window.localStorage.removeItem('_auth_token')
  } catch {
    // Storage may be blocked by browser privacy settings.
  }
}

function sessionExpired(): never {
  clearLegacyAuthToken()
  window.location.reload()
  throw new Error('Unauthorized')
}

export async function apiFetch(path: string, opts?: RequestInit) {
  const res = await fetch(API + path, {
    credentials: 'same-origin',
    ...opts,
    headers: { 'Content-Type': 'application/json', ...opts?.headers },
  })
  if (res.status === 401 && !path.startsWith('/auth/')) sessionExpired()
  if (!res.ok) throw new Error(await res.text())
  return res.json()
}

export type AuthState = 'loading' | 'open' | 'locked' | 'authed' | 'error'

export async function checkAuthState(): Promise<AuthState> {
  try {
    const data = await apiFetch('/auth/session')
    if (typeof data?.required !== 'boolean' || typeof data.authenticated !== 'boolean') return 'error'
    if (!data.required) return 'open'
    return data.authenticated ? 'authed' : 'locked'
  } catch {
    return 'error'
  }
}

export async function apiDownload(path: string, opts?: RequestInit) {
  const res = await fetch(API + path, {
    credentials: 'same-origin',
    ...opts,
    headers: {
      ...(opts?.body ? { 'Content-Type': 'application/json' } : {}),
      ...opts?.headers,
    },
  })
  if (res.status === 401) sessionExpired()
  if (!res.ok) throw new Error(await res.text())
  const blob = await res.blob()
  const disposition = res.headers.get('Content-Disposition') || ''
  const match = disposition.match(/filename\*=UTF-8''([^;]+)|filename="?([^"]+)"?/)
  const filename = decodeURIComponent(match?.[1] || match?.[2] || 'download')
  return { blob, filename }
}

export function triggerBrowserDownload(blob: Blob, filename: string) {
  const url = URL.createObjectURL(blob)
  const anchor = document.createElement('a')
  anchor.href = url
  anchor.download = filename
  anchor.click()
  URL.revokeObjectURL(url)
}
