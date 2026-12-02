import { describe, it, expect, vi, afterEach } from 'vitest'
import { minuteInShanghai, localMinute, editorImages } from './schedule'

afterEach(() => vi.useRealTimers())
describe('北京时间分钟预约', () => {
  it('不受浏览器本地时区影响', () => { vi.useFakeTimers(); vi.setSystemTime(new Date('2026-11-24T00:00:00Z')); expect(minuteInShanghai('2026-11-25T09:30')).toBe('2026-11-25T09:30:00+08:00'); expect(localMinute('2026-11-25T01:30:00Z')).toBe('2026-11-25T09:30') })
  it('拒绝过去、非法日期和秒数', () => { vi.useFakeTimers(); vi.setSystemTime(new Date('2026-11-24T00:00:00Z')); for (const value of ['2020-01-01T09:00', '2027-02-30T09:00', '2027-01-01T09:00:30', '']) expect(() => minuteInShanghai(value)).toThrow() })
  it('草稿图片转成受会话保护的预览，外部地址不转换', () => { const id = 'a'.repeat(32); expect(editorImages('<img src="/api/fire/media/' + id + '">')).toContain('/api/fire/admin/v1/article-media/'); expect(editorImages('<img src="https://external.test/x">')).toContain('https://external.test/x') })
})
