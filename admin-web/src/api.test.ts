import { afterEach, describe, expect, it, vi } from 'vitest'
import { api, ApiError } from './api'
afterEach(() => vi.unstubAllGlobals())
describe('safe API error references', () => {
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
