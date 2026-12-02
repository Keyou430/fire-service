import type { components } from './api.generated'

export type Article = components['schemas']['ArticleView']
export type ArticleInput = components['schemas']['ArticleInput']
export type ArticlePage = components['schemas']['ArticlePage']
export type Session = components['schemas']['IdentityView']
export type Integrations = components['schemas']['IntegrationView']
export type FloorHistory = components['schemas']['FloorHistory']
export type MediaView = components['schemas']['MediaView']
export type AlertPage = components['schemas']['AlertPage']
export type WeatherMonitor = components['schemas']['WeatherMonitorView']
export type WeatherLocationInput = components['schemas']['WeatherLocationInput']
export type DecisionInput = components['schemas']['DecisionInput']
export type DecisionView = components['schemas']['DecisionView']

let csrf = ''
export function setCsrf(value: string) { csrf = value }

export async function api<T>(path: string, options: RequestInit = {}): Promise<T> {
  const headers = new Headers(options.headers)
  if (options.body && !(options.body instanceof FormData)) headers.set('Content-Type', 'application/json')
  if (options.method && options.method !== 'GET') headers.set('X-CSRF-Token', csrf)
  const response = await fetch('/api/fire/admin/v1' + path, { ...options, headers, credentials: 'same-origin' })
  const result = await response.json().catch(() => ({ msg: '服务返回格式异常' }))
  if (!response.ok || result.code !== 200) throw new Error(result.msg || '请求失败，请稍后重试')
  return result.data as T
}

export function json(method: string, body: unknown): RequestInit {
  return { method, body: JSON.stringify(body) }
}

export type WeatherSettings = components['schemas']['WeatherSettingsView']
export type WeatherSettingsInput = components['schemas']['WeatherSettingsInput']
export type WeatherCredentials = components['schemas']['WeatherCredentialsView']
export type WeatherCredentialsInput = components['schemas']['WeatherCredentialsInput']

export type Runtime = components['schemas']['RuntimeView']
export type AttemptPage = components['schemas']['AttemptPage']
export type NotificationPage = components['schemas']['NotificationPage']

export type YiyiCapabilities = components['schemas']['YiyiCapabilities']
export type YiyiMember = components['schemas']['YiyiMember']
export type YiyiMemberPage = components['schemas']['YiyiMemberPage']
export type YiyiPreview = components['schemas']['YiyiPreviewView']
export type YiyiTask = components['schemas']['YiyiTaskView']
export type YiyiTaskPage = components['schemas']['YiyiTaskPage']
