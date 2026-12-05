import { afterEach, describe, expect, it, vi } from 'vitest'
import { api, ApiError } from './api'
afterEach(() => vi.unstubAllGlobals())
describe('safe API error references', () => {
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

it('preserves a sanitized diagnostic on API errors', async () => {
  const diagnostic = { source: 'query', stage: 'lookup', code: 'QUERY_FAILED', message: '查询失败', httpStatus: 502, businessCode: null, upstreamCode: null, upstreamMessage: null, upstreamRequestId: null }
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(JSON.stringify({ code: 502, msg: '查询失败', errorKey: 'query_failed', diagnostic }), { status: 502 })))
  await expect(api('/manual-yiyi/tasks/task-a/refresh')).rejects.toMatchObject({ status: 502, errorKey: 'query_failed', diagnostic })
})
