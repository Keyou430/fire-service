// @vitest-environment jsdom
import { describe, expect, it } from 'vitest'
import { sanitizePreview } from './sanitize'
it('renders permanent COS images in ordinary previews', () => {
  const src = 'https://media.wygzc.cn/com/test/perm/example/article.png'
  expect(clean('<img src="' + src + '">').querySelector('img')?.getAttribute('src')).toBe(src)
  for (const bad of [src + '?signature=temp', src.replace('media.', 'other.'), src.replace('/perm/', '/temp/')]) {
    expect(clean('<img src="' + bad + '">').querySelector('img')).toBeNull()
  }
  expect(clean('<video src="' + src + '"></video>').querySelector('video')).toBeNull()
})
it('keeps a same-origin published file grant but excludes lookalike URLs', () => {
  const path = '/api/fire/files/' + 'a'.repeat(43)
  const valid = location.origin + path
  for (const tag of ['img', 'video']) {
    for (const src of [valid, 'https://outside.test' + path, valid + '?extra=1', valid + '/other']) {
      const node = clean(`<${tag} src="${src}"></${tag}>`).querySelector(tag)
      expect(node?.getAttribute('src') ?? null).toBe(src === valid ? valid : null)
    }
  }
})
function clean(html: string, grayPublication = false) { const wrapper = document.createElement('div'); wrapper.append(sanitizePreview(html, grayPublication)); return wrapper }
describe('preview HTML trust boundary', () => {
  it('strips executable elements, event attributes, styles, classes and foreign namespaces', () => {
    const value = clean('<script>bad()</script><style>body{display:none}</style><iframe>hidden</iframe><svg><a onload="bad()">bad</a></svg><math><mtext>bad</mtext></math><h2 class="x" style="color:red" onclick="bad()" data-id="x" aria-label="bad">标题</h2>')
    expect(value.querySelector('script,style,iframe,svg,math')).toBeNull(); expect(value.querySelector('h2')?.attributes.length).toBe(0); expect(value.textContent).toBe('标题')
  })
  it.each(['javascript:alert(1)','data:text/html,bad','http://example.test','//example.test','/relative'])('removes unsafe or unsupported link %s', href => { expect(clean('<a href="'+href+'">链接</a>').querySelector('a')?.hasAttribute('href')).toBe(false) })
  it('preserves only HTTPS links and attributes on the correct tag', () => {
    const value = clean('<a href="https://example.test" title="说明" src="bad">链接</a><p title="bad" alt="bad">正文</p>')
    expect(value.querySelector('a')?.getAttribute('href')).toBe('https://example.test'); expect(value.querySelector('a')?.hasAttribute('src')).toBe(false); expect(value.querySelector('p')?.attributes.length).toBe(0)
  })
  it('accepts exact server media routes, not lookalikes or arbitrary external images', () => {
    const good = '/api/fire/media/'+'a'.repeat(32)
    const value = clean('<img src="'+good+'" alt="图"><img src="'+good+'/evil"><img src="'+good+'?x=1"><img src="https://example.test/x.png"><img src="/api/fire/admin/v1/article-media/'+'b'.repeat(32)+'">')
    expect(value.querySelectorAll('img')).toHaveLength(2); expect(value.querySelector('img')?.getAttribute('alt')).toBe('图')
  })
  it('handles malformed nesting without retaining active markup', () => { expect(clean('<table><svg><style><img src=x onerror=bad()></style></svg></table>').querySelector('[onerror],svg,style')).toBeNull() })
  it('allows verified gray fire image paths only in explicit gray publication mode', () => {
    const src = 'https://upstream.example.invalid/com/fire/img/test-fire-smoke.png?signature=example'
    const html = '<img src="' + src + '" alt="消防图片" onerror="bad()" style="display:none">'
    expect(clean(html).querySelector('img')).toBeNull()
    const image = clean(html, true).querySelector('img')
    expect(image?.getAttribute('src')).toBe(src)
    expect(image?.getAttribute('alt')).toBe('消防图片')
    expect(image?.hasAttribute('onerror')).toBe(false)
    expect(image?.hasAttribute('style')).toBe(false)
  })
  it.each([
    'http://upstream.example.invalid/com/fire/img/a.png', '//upstream.example.invalid/com/fire/img/a.png',
    'https://upstream.example.invalid.evil.test/com/fire/img/a.png', 'https://upstream.example.invalid@evil.test/com/fire/img/a.png',
    'https://user@upstream.example.invalid/com/fire/img/a.png', 'https://upstream.example.invalid:8443/com/fire/img/a.png',
    'https://upstream.example.invalid/com/manualUpload/a.png', 'https://upstream.example.invalid/com/fire/img/a.svg',
    'https://upstream.example.invalid/com/fire/img/../a.png', 'https://upstream.example.invalid/com/fire/img/%2e%2e%2fa.png',
    'https://upstream.example.invalid/com/fire/img/a.png/evil', 'https://upstream.example.invalid/com/fire/img/a.png#fragment'
  ])('still rejects unsupported gray image source %s', src => {
    expect(clean('<img src="' + src + '">', true).querySelector('img')).toBeNull()
  })

})

describe('video preview trust boundary', () => {
  it('keeps only controlled media videos and forces non-autoplay native controls', () => {
    const src = '/api/fire/media/' + 'a'.repeat(32)
    const video = clean('<video src="' + src + '" autoplay loop onerror="bad()" poster="https://outside.test/a.png"></video>').querySelector('video')!
    expect(video.getAttribute('src')).toBe(src); expect(video.hasAttribute('controls')).toBe(true); expect(video.getAttribute('preload')).toBe('metadata')
    expect(video.hasAttribute('autoplay')).toBe(false); expect(video.hasAttribute('onerror')).toBe(false); expect(video.hasAttribute('poster')).toBe(false); expect(video.hasAttribute('loop')).toBe(false)
  })
  it.each(['https://outside.test/a.mp4','javascript:alert(1)','/api/fire/media/' + 'a'.repeat(32) + '?other=1'])('rejects external and forged video source %s', src => {
    expect(clean('<video src="' + src + '"></video>').querySelector('video')).toBeNull()
  })
})
