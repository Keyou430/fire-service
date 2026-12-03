// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest'
import { createApp, defineComponent, h, nextTick, onMounted, reactive } from 'vue'
const resizeBridge = vi.hoisted(() => ({ emit: (_event: 'resize' | 'resize-start' | 'resize-end', _sizes: number[]) => {} }))
vi.mock('element-plus', async () => { const { defineComponent, h } = await import('vue'); const box = defineComponent({ setup(_, { slots, attrs }) { return () => h('div', attrs, slots.default?.()) } }); return { ElButton: box, ElSegmented: box, ElSlider: box, ElSplitter: defineComponent({ emits: ['resize', 'resize-start', 'resize-end'], setup(_, { slots, attrs, emit }) { resizeBridge.emit = (event, sizes) => emit(event, 0, sizes); return () => h('div', attrs, [h('div', { class: 'el-splitter-bar' }, h('div', { class: 'el-splitter-bar__dragger' })), slots.default?.()]) } }), ElSplitterPanel: box } })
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


  it('reports actual live sizes but persists only when a resize finishes', async () => {
    vi.spyOn(HTMLElement.prototype, 'clientWidth', 'get').mockReturnValue(1200)
    vi.stubGlobal('ResizeObserver', class { observe() {} disconnect() {} })
    host = document.createElement('div'); document.body.append(host); app = createApp(SplitPane, { storageKey: 'live-width', compact: true }); app.mount(host); await nextTick(); await nextTick()
    resizeBridge.emit('resize-start', [696, 504]); resizeBridge.emit('resize', [720,480]); await nextTick()
    expect(host.querySelector('.workspace-split')?.classList.contains('is-resizing')).toBe(true)
    expect(host.querySelector('[role="separator"]')?.getAttribute('aria-valuenow')).toBe('60')
    expect(host.querySelector('[role="separator"]')?.getAttribute('aria-valuetext')).toContain('60%')
    expect(localStorage.getItem('live-width')).toBeNull()
    expect([...host.querySelectorAll('button')].some(button => button.textContent === '恢复默认比例')).toBe(true)
    expect(host.querySelector('[aria-label="加宽编辑"]')).not.toBeNull()
    resizeBridge.emit('resize-end', [720,480]); await nextTick()
    expect(Number(localStorage.getItem('live-width'))).toBeCloseTo(.6)
    const handle = host.querySelector('[role="separator"]')!
    handle.dispatchEvent(new KeyboardEvent('keydown', { key:'ArrowRight', shiftKey:true, bubbles:true, cancelable:true })); await nextTick()
    expect(Number(localStorage.getItem('live-width'))).toBeCloseTo(.7)
  })
  it('does not squeeze two panels below minimum widths in compact mode', async () => {
    vi.spyOn(HTMLElement.prototype, 'clientWidth', 'get').mockReturnValue(600)
    vi.stubGlobal('ResizeObserver', class { observe() {} disconnect() {} })
    host = document.createElement('div'); document.body.append(host); app=createApp(SplitPane,{storageKey:'small-width',compact:true,breakpoint:0}); app.mount(host); await nextTick(); await nextTick()
    expect(host.querySelector('.workspace-split')?.classList.contains('is-single')).toBe(true)
    expect(host.querySelector('.split-end .split-content')?.hasAttribute('inert')).toBe(true)
    expect(host.querySelector('[role="separator"]')?.getAttribute('tabindex')).toBe('-1')
    expect(host.querySelector('.compact-layout-controls')).toBeNull()
  })

})
