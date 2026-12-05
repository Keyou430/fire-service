// @vitest-environment jsdom
import { createApp } from 'vue'
import { afterEach, expect, it, vi } from 'vitest'
import PreviewPane from './PreviewPane.vue'

afterEach(() => vi.unstubAllGlobals())

it.each(['news', 'notice'] as const)('allows native HTTPS link clicks in the %s preview without leaving the editor', kind => {
  vi.stubGlobal('ResizeObserver', class { observe() {} disconnect() {} })
  const host = document.createElement('div')
  document.body.append(host)
  const app = createApp(PreviewPane, {
    title: '消防提示', summary: '', kind, verifyState: 'local',
    html: '<p><a href="https://example.test/guide"><strong>阅读指南</strong></a></p>',
  })
  try {
    app.mount(host)
    const link = host.querySelector<HTMLAnchorElement>('.preview-canvas a')!
    let cancelledByPreview: boolean | undefined
    // 在事件冒泡出组件后记录状态，并阻止 jsdom 尝试实际访问外站。
    host.addEventListener('click', event => {
      cancelledByPreview = event.defaultPrevented
      event.preventDefault()
    }, { once: true })
    link.querySelector('strong')!.click()
    expect(cancelledByPreview).toBe(false)
    expect(link.href).toBe('https://example.test/guide')
    expect(link.target).toBe('_blank')
    expect(link.relList.contains('noopener')).toBe(true)
    expect(link.relList.contains('noreferrer')).toBe(true)
  } finally {
    app.unmount()
    host.remove()
  }
})
