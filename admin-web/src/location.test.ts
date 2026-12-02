import { afterEach, describe, expect, it, vi } from 'vitest'
import { locateBuilding } from './location'

afterEach(() => vi.unstubAllGlobals())
describe('管理员主动定位', () => {
  it('只在调用时获取一次候选位置，保留精度及采集时间', async () => {
    const getCurrentPosition = vi.fn((success: (value: unknown) => void, _failure?: unknown, _options?: PositionOptions) => success({ coords: { latitude: 23.1234567, longitude: 113.1234567, accuracy: 24 }, timestamp: 1795478400000 }))
    vi.stubGlobal('window', { isSecureContext: true }); vi.stubGlobal('navigator', { geolocation: { getCurrentPosition } })
    expect(getCurrentPosition).not.toHaveBeenCalled()
    await expect(locateBuilding()).resolves.toEqual({ latitude: 23.123457, longitude: 113.123457, accuracy: 24, locatedAt: new Date(1795478400000).toISOString() })
    expect(getCurrentPosition).toHaveBeenCalledOnce()
    expect(getCurrentPosition.mock.calls[0][2]).toMatchObject({ timeout: 10000, maximumAge: 0 })
  })
  it.each([1, 2, 3])('拒绝授权、不可用或超时只返回提示（%s）', async code => {
    vi.stubGlobal('window', { isSecureContext: true })
    vi.stubGlobal('navigator', { geolocation: { getCurrentPosition: (_success: unknown, error: (value: { code: number }) => void) => error({ code }) } })
    await expect(locateBuilding()).rejects.toThrow(/保留|不受影响/)
  })
  it('不安全页面不调用定位', async () => {
    const getCurrentPosition = vi.fn()
    vi.stubGlobal('window', { isSecureContext: false }); vi.stubGlobal('navigator', { geolocation: { getCurrentPosition } })
    await expect(locateBuilding()).rejects.toThrow('HTTPS'); expect(getCurrentPosition).not.toHaveBeenCalled()
  })
  it('不支持定位时提示手动设置', async () => {
    vi.stubGlobal('window', { isSecureContext: true }); vi.stubGlobal('navigator', {})
    await expect(locateBuilding()).rejects.toThrow('手动设置')
  })
})
