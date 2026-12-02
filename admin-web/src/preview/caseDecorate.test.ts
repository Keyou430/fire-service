// @vitest-environment jsdom
import { describe, expect, it } from 'vitest'
import { sanitizePreview } from './sanitize'
import { caseStyles, decorateCaseFragment } from './caseDecorate'
describe('fixed case decoration', () => {
  it.each(Object.keys(caseStyles))('sets a constant style on %s only after sanitizing', tag => { const fragment = decorateCaseFragment(sanitizePreview('<'+tag+' style="background:url(bad)">正文</'+tag+'>')); expect(fragment.querySelector(tag)?.getAttribute('style')).toBe(caseStyles[tag]); expect(fragment.textContent).toBe('正文') })
  it('is idempotent and does not change links or text', () => { const fragment = sanitizePreview('<h2>事故经过</h2><p>文字 &amp; 内容 <a href="https://example.test">来源</a></p>'); decorateCaseFragment(fragment); const first = fragment.querySelector('h2')?.outerHTML; decorateCaseFragment(fragment); expect(fragment.querySelector('h2')?.outerHTML).toBe(first); expect(fragment.querySelector('a')?.getAttribute('href')).toBe('https://example.test') })
})
