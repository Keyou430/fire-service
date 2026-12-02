// @vitest-environment jsdom
import { describe, expect, it } from 'vitest'
import { caseOutline } from './caseOutline'
describe('case outline hints', () => {
  it.each(['事故经过','一、事故经过','1. 事故经过','一 事故经过'])('recognizes %s', title => expect(caseOutline('<h2>'+title+'</h2><p>正文</p>')[0]).toEqual({ label: '事故经过', index: 0, filled: true }))
  it('distinguishes missing and empty and accepts valid image-only content', () => { const result = caseOutline('<h2>事故经过</h2><p></p><h2>隐患剖析</h2><img src="/api/fire/media/'+'a'.repeat(32)+'">'); expect(result[0]?.filled).toBe(false); expect(result[1]?.filled).toBe(true); expect(result[2]?.index).toBeNull() })
  it('uses the first matching heading and retains actual heading ordinals', () => { const result = caseOutline('<h2>其他说明</h2><h2>事故经过</h2><h2>事故经过</h2><p>后续正文</p>'); expect(result[0]).toEqual({ label: '事故经过', index: 1, filled: false }) })
})
