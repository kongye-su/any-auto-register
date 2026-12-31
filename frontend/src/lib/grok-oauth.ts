export const GROK_OAUTH_TASKS_PATH = '/platforms/grok/oauth-tasks'

export const GROK_OAUTH_MODES = ['authorize', 'refresh'] as const

export type GrokOAuthMode = (typeof GROK_OAUTH_MODES)[number]

export type GrokOAuthOptions = {
  mode: GrokOAuthMode
  concurrency: number
  useProxy: boolean
}

export function clampGrokOAuthConcurrency(value: number) {
  if (!Number.isFinite(value)) return 1
  return Math.min(Math.max(Math.trunc(value), 1), 5)
}

export function buildGrokOAuthRequest(
  ids: number[],
  options: GrokOAuthOptions,
) {
  return {
    ids,
    mode: options.mode,
    concurrency: clampGrokOAuthConcurrency(options.concurrency),
    use_proxy: Boolean(options.useProxy),
  }
}
