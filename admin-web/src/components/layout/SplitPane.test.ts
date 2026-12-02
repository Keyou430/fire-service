// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest'
import { createApp, defineComponent, h, nextTick, onMounted, reactive } from 'vue'
vi.mock('element-plus', async () => { const { defineComponent, h } = await import('vue'); const box = defineComponent({ setup(_, { slots, attrs }) { return () => h('div', attrs, slots.default?.()) } }); return { ElButton: box, ElSegmented: box, ElSlider: box, ElSplitter: defineComponent({ setup(_, { slots, attrs }) { return () => h('div', attrs, [h('div', { class: 'el-splitter-bar' }, h('div', { class: 'el-splitter-bar__dragger' })), slots.default?.()]) } }), ElSplitterPanel: box } })
import SplitPane from './SplitPane.vue'
let app: ReturnType<typeof createApp>, host: HTMLDivElement
afterEach(() => { app?.unmount(); host?.remove(); localStorage.clear(); vi.restoreAllMocks(); vi.unstubAllGlobals() })
describe('stable library splitter adapter', () => {
  it('keeps slot instances mounted while hiding and making the inactive panel inert', async () => { vi.spyOn(HTMLElement.prototype, 'clientWidth', 'get').mockReturnValue(1200); vi.stubGlobal('ResizeObserver', class { observe() {} disconnect() {} }); let mounts = 0; const probe = defineComponent({ setup() { onMounted(() => mounts++); return () => h('input', { value: '草稿' }) } }); const props = reactive({ storageKey: 'test-layout', mode: 'split' as 'split' | 'start-only' | 'end-only' }); host = document.createElement('div'); document.body.append(host); app = createApp({ setup: () => () => h(SplitPane, props, { start: () => h(probe), end: () => h('button','预览') }) }); app.mount(host); await nextTick(); expect(mounts).toBe(1); const input = host.querySelector('input'); props.mode = 'end-only'; await nextTick(); expect(host.querySelector('input')).toBe(input); expect(host.querySelector('.split-start .split-content')?.hasAttribute('inert')).toBe(true); props.mode = 'split'; await nextTick(); expect(mounts).toBe(1); expect(host.querySelector('.split-start .split-content')?.hasAttribute('inert')).toBe(false) })
  it('resets a compact divider on double click and supports keyboard adjustments without a slider', async () => {
    vi.spyOn(HTMLElement.prototype, 'clientWidth', 'get').mockReturnValue(1200)
    vi.stubGlobal('ResizeObserver', class { observe() {} disconnect() {} })
    localStorage.setItem('test-compact', '.5')
    host = document.createElement('div'); document.body.append(host)
    app = createApp(SplitPane, { storageKey: 'test-compact', compact: true, defaultRatio: .64 }); app.mount(host); await nextTick(); await nextTick()
    expect(host.querySelector('.split-toolbar')).toBeNull()
    const divider = host.querySelector('.el-splitter-bar__dragger') as HTMLElement
    expect(divider.getAttribute('role')).toBe('separator')
    expect(divider.tabIndex).toBe(0)
    divider.dispatchEvent(new MouseEvent('mousedown', { detail: 2, bubbles: true, cancelable: true })); await nextTick()
    expect(Number(localStorage.getItem('test-compact'))).toBeCloseTo(.64)
    divider.dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowRight', bubbles: true, cancelable: true })); await nextTick()
    expect(Number(localStorage.getItem('test-compact'))).toBeCloseTo(.66)
    divider.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true, cancelable: true })); await nextTick()
    expect(Number(localStorage.getItem('test-compact'))).toBeCloseTo(.64)
  })

})
