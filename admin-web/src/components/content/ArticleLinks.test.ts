// @vitest-environment jsdom
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { createApp, h, nextTick, ref } from 'vue'
const { apiMock } = vi.hoisted(() => ({ apiMock: vi.fn() }))
vi.mock('../../api', () => ({ api: apiMock, json: (method: string, body: unknown) => ({ method, body: JSON.stringify(body) }) }))
vi.mock('element-plus', async () => {
  const { defineComponent, h } = await import('vue')
  return {
    ElAlert: defineComponent({ props: ['title'], setup: p => () => h('p', { role: 'alert' }, p.title) }),
    ElSelect: defineComponent({ props: ['modelValue', 'disabled'], emits: ['update:modelValue','change'], setup(p, { slots, emit, attrs }) { return () => h('select', { ...attrs, multiple: true, disabled: p.disabled, onChange: () => { emit('update:modelValue', ['a'.repeat(32)]); emit('change') } }, slots.default?.()) } }),
    ElOption: defineComponent({ props: ['value','label'], setup: p => () => h('option', { value: p.value }, p.label) })
  }
})
import ArticleLinks from './ArticleLinks.vue'
import type { Article } from '../../api'
const article = { id: 'b'.repeat(32), title: '隔离草稿', content: '<p>正文</p>', summary: '', kind: 'news', revision: 2, publicationVersion: 3, publishedRevision: null, publishedAt: null, publicationBatch: 'test', status: 'draft' } as Article
let app: ReturnType<typeof createApp>, host: HTMLElement
let component: { save: (value: Article) => Promise<Article> }
const dirty = vi.fn()
async function flush() { for (let i = 0; i < 8; i++) await Promise.resolve(); await nextTick() }
async function mount(editable = true) {
  host = document.createElement('div'); document.body.append(host)
  app = createApp({ setup() { const view = ref(); return () => h(ArticleLinks, { ref: (value: unknown) => { component = value as typeof component; view.value = value }, article, editable, onDirty: dirty }) } })
  app.mount(host); await flush()
}
beforeEach(() => {
  dirty.mockClear(); apiMock.mockReset(); apiMock.mockImplementation(async (path: string, options?: RequestInit) => {
    if (options) return { ...article, publicationVersion: 4 }
    if (path === '/notice-options') return { items: [{ id: 'a'.repeat(32), title: '固定宣导' }] }
    return { weather: { source: 'qweather', region: '测试点', title: '测试预警', validFrom: new Date().toISOString(), expiresAt: new Date().toISOString(), capturedAt: new Date().toISOString(), reason: '来源已变化，需复核' }, notices: [{ id: null, title: '不可读宣导', available: false, reason: '已经撤回' }], noticeIds: [] }
  })
})
afterEach(() => { app?.unmount(); host?.remove() })
it('renders source review and withdrawn notice without inventing links', async () => {
  await mount(false)
  expect(host.textContent).toContain('来源已变化，需复核')
  expect(host.textContent).toContain('已经撤回')
  expect(host.querySelector('a')).toBeNull()
  expect(host.querySelector('select')).toBeNull()
  expect(apiMock.mock.calls.some(([path]) => path === '/notice-options')).toBe(false)
})
it('does not save selection implicitly; explicit draft save uses current versions', async () => {
  await mount()
  host.querySelector('select')!.dispatchEvent(new Event('change')); await flush()
  expect(dirty).toHaveBeenLastCalledWith(true)
  expect(apiMock.mock.calls.some(([, options]) => options)).toBe(false)
  const result = await component.save(article)
  expect(result.publicationVersion).toBe(4)
  const call = apiMock.mock.calls.find(([, options]) => options)
  expect(call?.[0]).toBe('/articles/' + article.id + '/links')
  expect(JSON.parse(call?.[1].body)).toEqual({ revision: 2, publicationVersion: 3, noticeIds: ['a'.repeat(32)] })
})
it('shows load failures and retains dirty selection after failed save', async () => {
  await mount()
  host.querySelector('select')!.dispatchEvent(new Event('change')); await flush()
  apiMock.mockRejectedValueOnce(new Error('版本已变化'))
  await expect(component.save(article)).rejects.toThrow('版本已变化')
  expect(dirty).toHaveBeenLastCalledWith(true)
})
