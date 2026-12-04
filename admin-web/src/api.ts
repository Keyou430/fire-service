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

export type AuditPage = components['schemas']['AuditPage']

export type YiyiDiagnostic = components['schemas']['YiyiDiagnostic']

export class ApiError extends Error {
  constructor(message: string, readonly status: number, readonly requestId = '', readonly errorKey = '', readonly diagnostic?: YiyiDiagnostic) {
    super(message + (requestId ? '（请求编号：' + requestId + '）' : ''))
    this.name = 'ApiError'
  }
}

let csrf = ''
export function setCsrf(value: string) { csrf = value }

export async function api<T>(path: string, options: RequestInit = {}): Promise<T> {
  const headers = new Headers(options.headers)
  if (options.body && !(options.body instanceof FormData)) headers.set('Content-Type', 'application/json')
  if (options.method && options.method !== 'GET') headers.set('X-CSRF-Token', csrf)
  let response: Response
  try { response = await fetch('/api/fire/admin/v1' + path, { ...options, headers, credentials: 'same-origin' }) }
  catch { throw new ApiError('网络连接失败，请检查网络或服务是否启动', 0) }
  const payload = await response.json().catch(() => null)
  const result = payload && typeof payload === 'object' ? payload : { msg: '服务返回格式异常' }
  if (!response.ok || result.code !== 200) {
    const id = response.headers.get('X-Request-Id') || result.requestId || ''
    throw new ApiError(result.msg || '请求失败，请稍后重试', response.status,
      /^[a-f0-9]{32}$/i.test(id) ? id : '', typeof result.errorKey === 'string' ? result.errorKey : '', result.diagnostic)
  }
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
