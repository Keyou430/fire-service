import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { api, ApiError, json, setCsrf } from './api'
beforeEach(() => {
  vi.spyOn(console, 'error').mockImplementation(() => {})
  vi.stubGlobal('location', new URL('https://grayscale.wygzc.cn/admin/'))
  setCsrf('')
})
afterEach(() => { vi.unstubAllGlobals(); vi.restoreAllMocks() })
describe('safe API error references', () => {
  it('identifies the reported block page and correlates each draft write without exposing inputs', async () => {
    const body = '<html>您的请求带有不合法参数，已被网站管理员设置拦截！ private-page</html>'
    const fetcher = vi.fn(async (_url: string, _options: RequestInit) => new Response(body, {
      headers: { 'Content-Type': 'text/html;Charset=utf-8', 'X-Request-Id': 'f'.repeat(32) },
    }))
    vi.stubGlobal('fetch', fetcher)
    const paths = ['/articles', '/articles/' + 'a'.repeat(32), '/articles/' + 'a'.repeat(32) + '/links']
    const ids = new Set<string>()
    for (const [index, path] of paths.entries()) {
      const method = index ? 'PUT' : 'POST'
      const error = await api(path + '?ticket=private-query', { method }).catch(e => e)
      const headers = new Headers(fetcher.mock.calls[index]![1].headers)
      const id = headers.get('X-Client-Request-Id')!
      if (!(error instanceof ApiError)) throw new Error('Expected ApiError')
      expect(error).toMatchObject({ errorKey: 'request_blocked', status: 200, requestId: 'f'.repeat(32) })
      expect(id).toMatch(/^[a-f0-9]{32}$/)
      expect(error.message).toContain(id)
      expect(error.message).toContain(method + ' /api/fire/admin/v1' + path.replace('a'.repeat(32), '{article_id}'))
      expect(error.message).toMatch(/\d{4}-\d{2}-\d{2}T[\d:.]+Z/)
      expect(error.message).not.toMatch(/private-|XSS/)
      ids.add(id)
    }
    expect(ids.size).toBe(paths.length)
  })
  it.each([
    ['<html>private-login-page</html>', 'text/html', 'HTML'],
    ['', 'application/json', '空响应'],
    ['{"partial":', 'application/json', '有效 JSON'],
    ['{"code":200}', 'application/json', 'data'],
  ])('identifies unusable successful responses without exposing their body', async (body, type, reason) => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(body, { headers: { 'Content-Type': type } })))
    const error = await api('/articles', { method: 'POST' }).catch(e => e)
    expect(error).toBeInstanceOf(ApiError)
    if (!(error instanceof ApiError)) throw new Error('Expected ApiError')
    expect(error.message).toContain('HTTP 200')
    expect(error.message).toContain(reason)
    expect(error.message).not.toContain('private-login-page')
  })
  it('preserves a login error wrapped in HTTP 200', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(Response.json({code:401,errorKey:'login_required',msg:'请登录'})))
    await expect(api('/articles')).rejects.toMatchObject({status:200,errorKey:'login_required',message:'请登录'})
  })
  it('preserves a server request id and error status', async () => {
    const id = 'a'.repeat(32)
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(JSON.stringify({code:409,msg:'版本冲突',errorKey:'conflict'}), {status:409,headers:{'X-Request-Id':id}})))
    await expect(api('/articles')).rejects.toMatchObject({name:'ApiError',status:409,requestId:id,errorKey:'conflict',message:'版本冲突（请求编号：'+id+'）'})
  })
  it('does not invent ids or echo low-level network errors', async () => {
    vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new Error('secret-url-and-token')))
    const error = await api('/session').catch(error => error)
    expect(error).toBeInstanceOf(ApiError)
    if (!(error instanceof ApiError)) throw new Error('Expected ApiError')
    expect(error.requestId).toBe(''); expect(error.status).toBe(0)
    expect(error.message).not.toContain('secret-')
  })
  it('keeps a usable request reference even when JSON has the wrong shape', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response('null', {status:502,headers:{'X-Request-Id':'d'.repeat(32)}})))
    await expect(api('/session')).rejects.toMatchObject({requestId:'d'.repeat(32),status:502})
  })
  it('rejects malformed request references', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(JSON.stringify({code:403,msg:'无权限',requestId:'secret-token'}), {status:403})))
    await expect(api('/session')).rejects.toMatchObject({requestId:'',message:'无权限'})
  })
})

describe('rich text JSON transport', () => {
  it.each(['POST', 'PUT'])('sends %s image and link drafts through the observed HTML filter without changing their content', async method => {
    const payload = {
      title: '消防巡查 👩‍🚒', summary: '1 < 2 & 3 > 2', kind: 'news',
      content: '<p>中文 &amp; emoji 👩‍🚒<a href="https://example.test/guide?a=1&amp;b=2">指南</a></p><img src="/api/fire/admin/v1/article-media/' + 'a'.repeat(32) + '">',
      ...(method === 'PUT' ? { revision: 1, publicationVersion: 1 } : {}),
    }
    const fetcher = vi.fn(async (_url: string, options: RequestInit) => {
      const body = String(options.body)
      if (/<(?:img|a)\s/i.test(body)) return new Response('<html>已被网站管理员设置拦截</html>', { headers: { 'Content-Type': 'text/html' } })
      return Response.json({ code: 200, data: JSON.parse(body) })
    })
    vi.stubGlobal('fetch', fetcher)
    setCsrf('csrf-test')
    const options = json(method, payload)
    options.headers = { 'Idempotency-Key': 'b'.repeat(32) }
    const path = method === 'POST' ? '/articles' : '/articles/' + 'a'.repeat(32)

    await expect(api(path, options)).resolves.toEqual(payload)

    expect(fetcher).toHaveBeenCalledTimes(1)
    const [url, sent] = fetcher.mock.calls[0]!
    expect(url).toBe('/api/fire/admin/v1' + path)
    expect(sent.method).toBe(method)
    expect(sent.credentials).toBe('same-origin')
    expect(String(sent.body)).not.toMatch(/[<>&]/)
    expect(JSON.parse(String(sent.body))).toEqual(payload)
    const headers = new Headers(sent.headers)
    expect(headers.get('Content-Type')).toBe('application/json')
    expect(headers.get('X-CSRF-Token')).toBe('csrf-test')
    expect(headers.get('Idempotency-Key')).toBe('b'.repeat(32))
    expect(headers.get('X-Client-Request-Id')).toMatch(/^[a-f0-9]{32}$/)
    expect(console.error).not.toHaveBeenCalled()
  })

  it('preserves literal escape sequences, quotes, HTML entities and line breaks after exactly one JSON parse', () => {
    const payload = { title: '引号 " 与反斜杠 \\', content: '<p>&lt;正文&gt; &amp; \\u003c \\u0026</p>\n下一行 🔥' }
    const body = json('PUT', payload).body as string
    expect(body).not.toMatch(/[<>&]/)
    expect(JSON.parse(body)).toEqual(payload)
  })

  it('keeps the full maximum-length article content after JSON decoding', () => {
    const content = '<p>' + '<>&火'.repeat(24998) + 'x</p>'
    expect(content.length).toBe(100000)
    const body = json('POST', { content }).body as string
    expect(/[<>&]/.test(body)).toBe(false)
    expect(JSON.parse(body).content).toBe(content)
  })

  it('preserves JSON values and an omitted body for other existing callers', () => {
    for (const value of [null, false, 0, '', ['a', { revision: 2 }], { confirm: true, requestKey: 'test' }]) {
      expect(JSON.parse(json('POST', value).body as string)).toEqual(value)
    }
    expect(json('POST', undefined)).toEqual({ method: 'POST', body: undefined })
  })
})

describe('draft failure endpoint diagnostics', () => {
  it('prints the requested and final response endpoints for a block page without leaking inputs', async () => {
    const response = new Response('<html>已被网站管理员设置拦截 private-response</html>', {
      headers: { 'Content-Type': 'text/html;Charset=utf-8' },
    })
    Object.defineProperty(response, 'url', { value: 'https://private-user:private-password@grayscale.wygzc.cn/api/fire/admin/v1/articles?ticket=private-response-ticket#private-fragment' })
    const fetcher = vi.fn().mockResolvedValue(response)
    vi.stubGlobal('fetch', fetcher)

    await expect(api('/articles?ticket=private-request-ticket', {
      method: 'POST', body: '{"content":"private-body"}', headers: { Authorization: 'Bearer private-token' },
    })).rejects.toMatchObject({ errorKey: 'request_blocked' })

    const clientRequestId = new Headers(fetcher.mock.calls[0]![1].headers).get('X-Client-Request-Id')
    expect(console.error).toHaveBeenCalledExactlyOnceWith('[fire-api]', {
      event: 'draft.request.failed', startedAt: expect.stringMatching(/^\d{4}-\d{2}-\d{2}T[\d:.]+Z$/),
      method: 'POST', requestUrl: 'https://grayscale.wygzc.cn/api/fire/admin/v1/articles',
      responseUrl: 'https://grayscale.wygzc.cn/api/fire/admin/v1/articles', redirected: false,
      status: 200, contentType: 'text/html;Charset=utf-8', clientRequestId, requestId: '', errorKey: 'request_blocked',
    })
    expect(JSON.stringify(vi.mocked(console.error).mock.calls)).not.toContain('private-')
  })

  it('keeps a failed update endpoint and server correlation when the response redirects', async () => {
    const response = new Response('<html>private-login-page</html>', {
      headers: { 'Content-Type': 'text/html', 'X-Request-Id': 'a'.repeat(32) },
    })
    Object.defineProperties(response, {
      url: { value: 'https://grayscale.wygzc.cn/auth/shuguan/start?ticket=private-ticket' },
      redirected: { value: true },
    })
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(response))
    await expect(api('/articles/' + 'b'.repeat(32), { method: 'PUT' })).rejects.toMatchObject({ errorKey: 'invalid_response' })
    expect(console.error).toHaveBeenCalledExactlyOnceWith('[fire-api]', expect.objectContaining({
      method: 'PUT', requestUrl: 'https://grayscale.wygzc.cn/api/fire/admin/v1/articles/' + 'b'.repeat(32),
      responseUrl: 'https://grayscale.wygzc.cn/auth/shuguan/start', redirected: true, requestId: 'a'.repeat(32),
    }))
    expect(JSON.stringify(vi.mocked(console.error).mock.calls)).not.toContain('private-')
  })

  it('prints the endpoint when a network failure has no server response', async () => {
    vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new Error('private-network-error')))
    await expect(api('/articles', { method: 'POST' })).rejects.toMatchObject({ status: 0 })
    expect(console.error).toHaveBeenCalledExactlyOnceWith('[fire-api]', expect.objectContaining({
      requestUrl: 'https://grayscale.wygzc.cn/api/fire/admin/v1/articles', responseUrl: '', redirected: false,
      status: 0, contentType: '', requestId: '', errorKey: 'network_error',
    }))
    expect(JSON.stringify(vi.mocked(console.error).mock.calls)).not.toContain('private-')
  })

  it('prints valid business failures without logging their response messages', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(Response.json({ code: 409, msg: 'private-business-message', errorKey: 'conflict' }, {
      status: 409, headers: { 'X-Request-Id': 'c'.repeat(32) },
    })))
    await expect(api('/articles', { method: 'POST' })).rejects.toMatchObject({ status: 409, errorKey: 'conflict' })
    expect(console.error).toHaveBeenCalledExactlyOnceWith('[fire-api]', expect.objectContaining({
      status: 409, requestId: 'c'.repeat(32), errorKey: 'conflict',
    }))
    expect(JSON.stringify(vi.mocked(console.error).mock.calls)).not.toContain('private-')
  })

  it('does not log successful draft writes or unrelated API failures', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValueOnce(Response.json({ code: 200, data: { id: 'saved' } }))
      .mockResolvedValueOnce(Response.json({ code: 401, msg: '请登录', errorKey: 'login_required' }, { status: 401 })))
    await expect(api('/articles', { method: 'POST' })).resolves.toEqual({ id: 'saved' })
    await expect(api('/session')).rejects.toMatchObject({ status: 401 })
    expect(console.error).not.toHaveBeenCalled()
  })
})

it('preserves a sanitized diagnostic on API errors', async () => {
  const diagnostic = { source: 'query', stage: 'lookup', code: 'QUERY_FAILED', message: '查询失败', httpStatus: 502, businessCode: null, upstreamCode: null, upstreamMessage: null, upstreamRequestId: null }
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(JSON.stringify({ code: 502, msg: '查询失败', errorKey: 'query_failed', diagnostic }), { status: 502 })))
  await expect(api('/manual-yiyi/tasks/task-a/refresh')).rejects.toMatchObject({ status: 502, errorKey: 'query_failed', diagnostic })
})
