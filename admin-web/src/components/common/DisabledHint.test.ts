// @vitest-environment jsdom
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { createApp, h, nextTick } from 'vue'
import DisabledHint from './DisabledHint.vue'
let app: ReturnType<typeof createApp>, host: HTMLDivElement
const flush = async () => { await nextTick(); await vi.advanceTimersByTimeAsync(1); await nextTick() }
beforeEach(() => {
  vi.useFakeTimers()
  vi.stubGlobal('ResizeObserver', class { observe() {} unobserve() {} disconnect() {} })
  host = document.createElement('div'); document.body.append(host)
})
afterEach(() => { app?.unmount(); host.remove(); vi.useRealTimers(); vi.unstubAllGlobals() })
async function mount(reason = '请先发布文章', disabled = true) {
  const clicked = vi.fn()
  app = createApp({ render: () => h(DisabledHint, { reason }, { default: () => h('button', { disabled, onClick: clicked }, '立即发送') }) })
  app.mount(host); await nextTick()
  return clicked
}
it('keeps the native control disabled and exposes its precise reason to keyboard focus', async () => {
  const clicked = await mount()
  const wrapper = host.querySelector('.disabled-hint') as HTMLElement
  expect(wrapper.tabIndex).toBe(0)
  expect(wrapper.getAttribute('aria-description')).toBe('请先发布文章')
  ;(host.querySelector('button') as HTMLButtonElement).click()
  expect(clicked).not.toHaveBeenCalled()
})
it('shows the reason immediately on hover without a configured dwell delay', async () => {
  await mount()
  host.querySelector('.disabled-hint')?.dispatchEvent(new MouseEvent('mouseenter'))
  await flush()
  expect(document.querySelector('[role="tooltip"]')?.textContent).toContain('请先发布文章')
})
it('also shows the same reason on keyboard focus', async () => {
  await mount()
  ;(host.querySelector('.disabled-hint') as HTMLElement).focus()
  await flush()
  expect(document.querySelector('[role="tooltip"]')?.textContent).toContain('请先发布文章')
})
it('does not add a keyboard stop or interfere with an enabled action', async () => {
  const clicked = await mount('', false)
  expect(host.querySelector('.disabled-hint')?.hasAttribute('tabindex')).toBe(false)
  ;(host.querySelector('button') as HTMLButtonElement).click()
  expect(clicked).toHaveBeenCalledOnce()
  expect(host.querySelector('[data-disabled-reason]')).toBeNull()
})
