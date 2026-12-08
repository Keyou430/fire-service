import type { components } from './api.generated'
import { createOperationId } from './operationId'

export type Article = components['schemas']['ArticleView']
export type ArticleInput = components['schemas']['ArticleInput']
export type ArticlePage = components['schemas']['ArticlePage']
export type Session = components['schemas']['IdentityView']
export type Integrations = components['schemas']['IntegrationView']
export type FloorHistory = components['schemas']['FloorHistory']
export type MediaView = components['schemas']['MediaView']
export type ImagePreview = components['schemas']['ImagePreviewView']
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

function draftWriteRoute(method: string, path: string): string {
  const route = path.split('?', 1)[0] ?? ''
  if (method === 'POST' && route === '/articles') return route
  if (method === 'PUT' && /^\/articles\/[0-9a-f]{32}(?:\/links)?$/.test(route)) {
    return route.replace(/[0-9a-f]{32}/, '{article_id}')
  }
  return ''
}

function diagnosticUrl(value: string): string {
  if (!value) return ''
  try {
    const url = new URL(value, globalThis.location?.origin)
    return url.origin + url.pathname
  } catch { return '' }
}

export async function api<T>(path: string, options: RequestInit = {}): Promise<T> {
  const headers = new Headers(options.headers)
  if (!headers.has('Accept')) headers.set('Accept', 'application/json')
  if (options.body && !(options.body instanceof FormData)) headers.set('Content-Type', 'application/json')
  if (options.method && options.method !== 'GET') headers.set('X-CSRF-Token', csrf)
  const method = (options.method || 'GET').toUpperCase()
  const route = draftWriteRoute(method, path)
  const startedAt = new Date().toISOString()
  const requestUrl = '/api/fire/admin/v1' + path
  let clientRequestId = ''
  let reference = ''
  if (route) {
    // 上游可能直接返回拦截页，浏览器先生成独立编号，方便与服务端记录核对。
    const id = createOperationId()
    clientRequestId = id
    headers.set('X-Client-Request-Id', id)
    reference = '。' + startedAt + ' · ' + method + ' /api/fire/admin/v1' + route + ' · 客户端编号 ' + id
  }
  let response: Response | undefined
  const fail = (error: ApiError): ApiError => {
    if (route) {
      // 仅打印草稿失败的协议元数据；URL 去掉凭据、查询串和片段，不输出正文、请求头或响应原文。
      console.error('[fire-api]', {
        event: 'draft.request.failed', startedAt, method, requestUrl: diagnosticUrl(requestUrl),
        responseUrl: diagnosticUrl(response?.url || ''), redirected: response?.redirected || false,
        status: error.status, contentType: response?.headers.get('Content-Type') || '',
        clientRequestId, requestId: error.requestId, errorKey: error.errorKey || (error.status === 0 ? 'network_error' : ''),
      })
    }
    return error
  }
  try { response = await fetch(requestUrl, { ...options, headers, credentials: 'same-origin' }) }
  catch { throw fail(new ApiError('网络连接失败，请检查网络或服务是否启动' + reference, 0)) }
  const headerId = response.headers.get('X-Request-Id') || ''
  const formatError = (reason: string, key = 'invalid_response') => fail(new ApiError(
    `消防接口返回${reason}（HTTP ${response.status}）` + reference, response.status,
    /^[a-f0-9]{32}$/i.test(headerId) ? headerId : '', key))
  let raw: string
  try { raw = await response.text() } catch { throw formatError('的内容读取中断') }
  if (!raw.trim()) throw formatError('空响应')
  let result
  try { result = JSON.parse(raw) } catch {
    if (response.headers.get('Content-Type')?.toLowerCase().includes('text/html') || /^\s*(?:<!doctype html|<html\b)/i.test(raw)) {
      if (raw.includes('已被网站管理员设置拦截')) {
        throw formatError('了网站拦截页，请将这条提示转给维护人员核对拦截记录', 'request_blocked')
      }
      throw formatError('了 HTML 页面，请核对登录跳转和 /api/fire/ 的代理配置')
    }
    throw formatError('的内容不是有效 JSON')
  }
  if (!result || typeof result !== 'object' || Array.isArray(result) || typeof result.code !== 'number') {
    throw formatError('的 JSON 缺少有效的 code 字段')
  }
  if (!response.ok || result.code !== 200) {
    const id = headerId || result.requestId || ''
    throw fail(new ApiError(result.msg || '请求失败，请稍后重试', response.status,
      /^[a-f0-9]{32}$/i.test(id) ? id : '', typeof result.errorKey === 'string' ? result.errorKey : '', result.diagnostic))
  }
  if (!('data' in result)) throw formatError('的成功响应缺少 data 字段')
  return result.data as T
}

export function json(method: string, body: unknown): RequestInit {
  // 标准 JSON 转义避免入口把富文本标签当作请求语法；后端解析后原样还原，继续执行 HTML 清洗。
  const serialized = JSON.stringify(body)?.replace(/</g, '\\u003c').replace(/>/g, '\\u003e').replace(/&/g, '\\u0026')
  return { method, body: serialized }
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
