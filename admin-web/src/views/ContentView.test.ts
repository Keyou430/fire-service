// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { createApp, nextTick } from 'vue'
const { apiMock, sendShowMock } = vi.hoisted(() => ({ apiMock: vi.fn(), sendShowMock: vi.fn() }))
vi.mock('../api', () => ({ api: apiMock, json: (method: string, body: unknown) => ({ method, body: JSON.stringify(body) }) }))
vi.mock('element-plus', async () => {
  const { defineComponent, h, ref } = await import('vue')
  const box = defineComponent({ setup(_, { slots, attrs }) { return () => h('div', attrs, slots.default?.()) } })
  const button = defineComponent({ props: ['disabled','loading'], emits: ['click'], setup(props, { slots, emit, attrs }) { return () => h('button', { ...attrs, type: 'button', disabled: props.disabled || props.loading, onClick: (event: Event) => emit('click', event) }, slots.default?.()) } })
  const input = defineComponent({ props: ['modelValue','disabled','type'], emits: ['update:modelValue'], setup(props, { emit, attrs, expose }) { const element = ref<HTMLInputElement>(); expose({ focus: () => element.value?.focus() }); return () => h(props.type === 'textarea' ? 'textarea' : 'input', { ...attrs, ref: element, value: props.modelValue, disabled: props.disabled, onInput: (event: Event) => emit('update:modelValue', (event.target as HTMLInputElement).value) }) } })
  const drawer = defineComponent({ props: ['modelValue','title'], setup(props, { slots }) { return () => props.modelValue ? h('div', { role: 'dialog', 'aria-label': props.title }, [slots.default?.(),slots.footer?.()]) : null } })
  const select = defineComponent({ props: ['modelValue'], emits: ['update:modelValue'], setup(props,{ slots, emit, attrs }) { return () => h('select', { ...attrs, value: props.modelValue, onChange: (e: Event) => emit('update:modelValue', (e.target as HTMLSelectElement).value) }, slots.default?.()) } })
  const option = defineComponent({ props: ['value','label'], setup(props) { return () => h('option', { value: props.value }, props.label) } })
  const dropdown = defineComponent({ props: { disabled: Boolean, splitButton: Boolean }, emits: ['click','command'], setup(props,{slots,emit,attrs}) { return () => h('div', attrs, [props.splitButton ? h('button', { disabled: props.disabled, onClick: () => emit('click') }, slots.default?.()) : slots.default?.(), h('div', { onClick: (e: MouseEvent) => { const item=(e.target as HTMLElement).closest<HTMLButtonElement>('[data-command]'); if (item && !item.disabled && !props.disabled) emit('command', item.dataset.command) } }, slots.dropdown?.())]) } })
  const item = defineComponent({ props: ['command','disabled'], setup(props,{slots}) { return () => h('button',{ 'data-command': props.command, disabled: props.disabled }, slots.default?.()) } })
  return { ElDropdown: dropdown, ElDropdownMenu: box, ElDropdownItem: item, ElTooltip: box, ElDialog: drawer, ElButton: button, ElInput: input, ElSelect: select, ElOption: option, ElDrawer: drawer, ElAlert: defineComponent({ props: ['title'], setup(props, { slots }) { return () => h('div', [props.title, slots.default?.()]) } }), ElForm: box, ElFormItem: box, ElEmpty: box, ElSegmented: box, ElSkeleton: box, ElTag: box, ElMessage: { error: vi.fn(), warning: vi.fn(), success: vi.fn() }, ElMessageBox: { confirm: vi.fn().mockResolvedValue('confirm') } }
})
const editedBody = vi.hoisted(() => vi.fn())
const imageResolver = vi.hoisted(() => ({ resolve: undefined as undefined | ((source: string) => Promise<string>), resolveVideo: undefined as undefined | ((source: string) => Promise<string>) }))
vi.mock('../components/BodyEditor.vue', async () => { const { defineComponent, h, watchEffect } = await import('vue'); return { default: defineComponent({ props: ['modelValue', 'resolveImage', 'resolveVideo'], setup(props, { expose }) { watchEffect(() => { imageResolver.resolve = props.resolveImage; imageResolver.resolveVideo = props.resolveVideo }); expose({ getContent: () => editedBody() ?? props.modelValue, hasChanges: () => false, isUploading: () => false, focusSection() {}, insertCase() {} }); return () => h('div', { 'data-editor': '' }, props.modelValue) } }) } })
vi.mock('../components/layout/SplitPane.vue', async () => { const { defineComponent, h } = await import('vue'); return { default: defineComponent({ setup(_, { slots }) { return () => h('div', [slots.start?.(), slots.end?.()]) } }) } })
vi.mock('../components/preview/PreviewPane.vue', async () => { const { defineComponent, h } = await import('vue'); return { default: defineComponent({ props: ['verifyState','html'], setup(props, { slots }) { return () => h('div', { 'data-preview-state': props.verifyState }, [props.html, slots.actions?.()]) } }) } })
vi.mock('../components/ManualYiyiSend.vue', async () => { const { defineComponent, h } = await import('vue'); return { default: defineComponent({ setup(_, { expose }) { expose({ show: sendShowMock }); return () => h('div', { 'data-manual-send': '' }) } }) } })
vi.mock('../components/content/ArticleLinks.vue', async () => { const { defineComponent, h } = await import('vue'); return { default: defineComponent({ setup(_, { expose }) { expose({ save: async (article: unknown) => article }); return () => h('div', { 'data-article-links': '' }) } }) } })
import ContentView from './ContentView.vue'
const refreshSession = vi.fn()
const draft = { id: 'article-a', title: '检查电器线路', summary: '下班巡查', content: '<p>原始正文</p>', kind: 'news', revision: 1, publishedRevision: null, publishedAt: null, publicationBatch: '', publicationVersion: 1, publicationReason: '', status: 'draft' }
let host: HTMLDivElement, app: ReturnType<typeof createApp>
const flush = async () => { for (let i = 0; i < 8; i++) await Promise.resolve(); await nextTick() }
function button(label: string) { const found = [...host.querySelectorAll('button')].find(item => item.getAttribute('aria-label') === label || item.textContent?.trim() === label); if (!found) throw new Error('Button missing: ' + label); return found }
async function mount(permissions = ['fire.content.edit','fire.content.publish'], recoveryKey = 'fire-test:org1:editor') { host = document.createElement('div'); document.body.append(host); app = createApp(ContentView, { permissions, refreshSession, recoveryKey }); app.mount(host); await flush(); ([...host.querySelectorAll('button')].find(item => item.textContent?.startsWith('内容列表')) as HTMLButtonElement).click(); await flush() }
beforeEach(() => { refreshSession.mockReset().mockResolvedValue(undefined); vi.stubGlobal('innerWidth', 1920); vi.spyOn(HTMLElement.prototype, 'clientWidth', 'get').mockReturnValue(1888); vi.stubGlobal('ResizeObserver', class { observe() {} disconnect() {} }); apiMock.mockReset(); sendShowMock.mockReset(); apiMock.mockImplementation(async (path: string, options?: RequestInit) => path.split('?')[0] === '/articles' && !options ? { items: [draft, { ...draft, id: 'article-b', title: '检查消防通道' }] } : { ...draft, revision: 2 }) })
afterEach(() => { sessionStorage.clear(); editedBody.mockReset(); app?.unmount(); host?.remove(); vi.restoreAllMocks(); vi.unstubAllGlobals(); vi.useRealTimers() })
describe('content workflow preserves business operations', () => {
  it('renews historical image access without resetting unsaved content', async () => {
    await mount()
    ;(host.querySelector('.article-item') as HTMLButtonElement).click(); await flush()
    const title = host.querySelector('[aria-label="文章标题"]') as HTMLInputElement
    title.value = '保留未保存标题'; title.dispatchEvent(new Event('input', { bubbles: true })); await flush()
    const source = '/api/fire/admin/v1/article-media/' + 'a'.repeat(32)
    const url = location.origin + '/api/fire/files/' + 'b'.repeat(43)
    apiMock.mockResolvedValueOnce({ previewUrl: url, expiresAt: '2099-01-01T00:00:00Z' })
    expect(imageResolver.resolve).toBeTypeOf('function')
    expect(await imageResolver.resolve!(source)).toBe(url)
    expect(refreshSession).toHaveBeenCalledWith('image')
    expect(apiMock).toHaveBeenLastCalledWith('/articles/article-a/image-preview', { method: 'POST', body: JSON.stringify({ source }) })
    expect(title.value).toBe('保留未保存标题')
    expect(apiMock.mock.calls.some(([, options]) => options?.method === 'PUT')).toBe(false)
  })

  it('does not issue an image grant when the authenticated account or organization has changed', async () => {
    await mount()
    ;(host.querySelector('.article-item') as HTMLButtonElement).click(); await flush()
    refreshSession.mockRejectedValueOnce(new Error('当前登录账号或单位已改变'))
    await expect(imageResolver.resolve!('/api/fire/admin/v1/article-media/' + 'a'.repeat(32))).rejects.toThrow('单位已改变')
    expect(apiMock.mock.calls.some(([path]) => path.endsWith('/image-preview'))).toBe(false)
  })

  it('resolves native video playback using a short-lived URL without changing saved HTML', async () => {
    await mount()
    ;(host.querySelector('.article-item') as HTMLButtonElement).click(); await flush()
    const source = '/api/fire/media/' + 'a'.repeat(32), grant = location.origin + '/api/fire/files/' + 'b'.repeat(43)
    apiMock.mockResolvedValueOnce({ previewUrl: grant, expiresAt: '2099-01-01T00:00:00Z' })
    expect(await imageResolver.resolveVideo!(source)).toBe(grant)
    expect(refreshSession).toHaveBeenCalledWith('image')
    expect(apiMock).toHaveBeenLastCalledWith('/article-media/' + 'a'.repeat(32) + '/playback', { method: 'POST', body: JSON.stringify({ source, articleId: draft.id }) })
    expect(host.querySelector('[data-editor]')?.textContent).not.toContain('/api/fire/files/')
  })

  it('renews an expired video grant only when it still identifies the selected article revision', async () => {
    await mount()
    ;(host.querySelector('.article-item') as HTMLButtonElement).click(); await flush()
    const old = location.origin + '/api/fire/files/' + 'b'.repeat(43), current = '/api/fire/admin/v1/article-media/' + 'a'.repeat(32)
    const latest = { ...draft, content: '<p>正文</p><video src="' + current + '"></video>' }
    editedBody.mockReturnValue('<p>正文</p><video src="' + old + '"></video>')
    apiMock.mockResolvedValueOnce(latest).mockResolvedValueOnce({ previewUrl: location.origin + '/api/fire/files/' + 'c'.repeat(43) })
    const url = await imageResolver.resolveVideo!(old)
    expect(url).toBe(location.origin + '/api/fire/files/' + 'c'.repeat(43))
    expect(apiMock.mock.calls.slice(-2)).toEqual([
      ['/articles/article-a'],
      ['/article-media/' + 'a'.repeat(32) + '/playback', { method: 'POST', body: JSON.stringify({ source: old, articleId: draft.id }) }],
    ])
  })

  it('allows a newly uploaded video to play before its article is saved', async () => {
    await mount()
    button('新建消防资讯').click(); await flush()
    const source = '/api/fire/admin/v1/article-media/' + 'a'.repeat(32), grant = location.origin + '/api/fire/files/' + 'b'.repeat(43)
    apiMock.mockResolvedValueOnce({ previewUrl: grant })
    expect(await imageResolver.resolveVideo!(source)).toBe(grant)
    expect(apiMock).toHaveBeenLastCalledWith('/article-media/' + 'a'.repeat(32) + '/playback', { method: 'POST', body: JSON.stringify({ source }) })
  })

  it('renews video access for a sender using the latest published grant', async () => {
    const old = location.origin + '/api/fire/files/' + 'b'.repeat(43), fresh = location.origin + '/api/fire/files/' + 'c'.repeat(43)
    const formal = { ...draft, status: 'published', publishedRevision: 1, content: '<video src="' + old + '"></video>' }
    apiMock.mockResolvedValueOnce({ items: [formal], hasMore: false })
    await mount(['fire.content.send'])
    ;(host.querySelector('.article-item') as HTMLButtonElement).click(); await flush()
    apiMock.mockResolvedValueOnce({ ...formal, content: '<video src="' + fresh + '"></video>' })
    expect(await imageResolver.resolveVideo!(old)).toBe(fresh)
    expect(apiMock.mock.calls.some(([path]) => path.endsWith('/playback'))).toBe(false)
  })

  it('refreshes an expired file source before requesting a replacement without rewriting the editor', async () => {
    const old = location.origin + '/api/fire/files/' + 'a'.repeat(43), fresh = location.origin + '/api/fire/files/' + 'b'.repeat(43)
    const article = { ...draft, content: '<p>保留正文</p><img src="' + old + '">' }
    apiMock.mockResolvedValueOnce({ items: [article], hasMore: false })
    await mount()
    ;(host.querySelector('.article-item') as HTMLButtonElement).click(); await flush()
    apiMock.mockResolvedValueOnce({ ...article, content: '<p>保留正文</p><img src="' + fresh + '">' }).mockResolvedValueOnce({ previewUrl: fresh })
    expect(await imageResolver.resolve!(old)).toBe(fresh)
    expect(apiMock).toHaveBeenLastCalledWith('/articles/article-a/image-preview', { method: 'POST', body: JSON.stringify({ source: fresh }) })
    expect(host.querySelector('[data-editor]')?.textContent).toContain(old)
  })

  it('restores a blocked new draft after reload for the same editor without posting it again', async () => {
    const body = '<p><a href="https://example.test/guide">指南</a></p><img src="/api/fire/admin/v1/article-media/' + 'a'.repeat(32) + '">'
    await mount()
    button('新建消防资讯').click(); await flush()
    const title = host.querySelector('[aria-label="文章标题"]') as HTMLTextAreaElement
    title.value = '巡查草稿'; title.dispatchEvent(new Event('input', { bubbles: true }))
    editedBody.mockReturnValueOnce(body)
    apiMock.mockRejectedValueOnce(Object.assign(new Error('网站拦截页'), { status: 200, errorKey: 'request_blocked' }))
    button('保存草稿').click(); await flush()
    expect(host.textContent).toContain('已暂存本次提交')
    const remount = async (permissions: string[], scope: string) => {
      app.unmount(); host.remove(); await mount(permissions, scope)
    }
    await remount(['fire.content.edit'], 'fire-test:org2:editor')
    expect(host.textContent).not.toContain('巡查草稿')
    await remount(['fire.content.publish'], 'fire-test:org1:editor')
    expect(host.textContent).not.toContain('巡查草稿')
    await remount(['fire.content.edit'], 'fire-test:org1:editor')
    expect(host.textContent).toContain('巡查草稿')
    button('恢复本地草稿').click(); await flush()
    expect((host.querySelector('[aria-label="文章标题"]') as HTMLTextAreaElement).value).toBe('巡查草稿')
    expect(host.querySelector('[data-editor]')?.textContent).toContain('https://example.test/guide')
    expect(host.querySelector('[data-editor]')?.textContent).toContain('/article-media/' + 'a'.repeat(32))
    expect(apiMock.mock.calls.filter(([, opts]) => opts?.method)).toHaveLength(1)
    button('保存草稿').click(); await flush()
    const writes = apiMock.mock.calls.filter(([, opts]) => opts?.method)
    expect(writes).toHaveLength(2)
    const creationKey = new Headers(writes[0]![1].headers).get('Idempotency-Key')
    expect(creationKey).toMatch(/^[a-f0-9]{32}$/)
    expect(new Headers(writes[1]![1].headers).get('Idempotency-Key')).toBe(creationKey)
    await remount(['fire.content.edit'], 'fire-test:org1:editor')
    expect(host.textContent).not.toContain('恢复本地草稿')
  })
  it('keeps edits visible and reports a failed tab backup when storage is full', async () => {
    await mount(); button('新建固定宣导').click(); await flush()
    const title = host.querySelector('[aria-label="文章标题"]') as HTMLTextAreaElement
    title.value = '保留当前页'; title.dispatchEvent(new Event('input', { bubbles: true }))
    vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => { throw new DOMException('quota', 'QuotaExceededError') })
    apiMock.mockRejectedValueOnce(Object.assign(new Error('网站拦截页'), { status: 200, errorKey: 'request_blocked' }))
    button('保存草稿').click(); await flush()
    expect(host.textContent).toContain('浏览器暂存失败')
    expect(title.value).toBe('保留当前页')
    expect(host.textContent).not.toContain('已暂存本次提交')
  })
  it('opens refreshed revisions after a blocked save without losing edits or repeating the write', async () => {
    await mount()
    ;(host.querySelector('.article-item') as HTMLButtonElement).click(); await flush()
    const title = host.querySelector('[aria-label="文章标题"]') as HTMLInputElement
    title.value = '留在本页的修改'; title.dispatchEvent(new Event('input', { bubbles: true }))
    apiMock.mockRejectedValueOnce(Object.assign(new Error('网站拦截页'), { status: 200, errorKey: 'request_blocked' }))
    button('保存草稿').click(); await flush()
    expect(host.textContent).toContain('保存结果尚未确认')
    apiMock.mockResolvedValueOnce({ items: [{ ...draft, revision: 3 }] })
    button('核对内容列表').click(); await flush()
    const row = host.querySelector('[role="dialog"][aria-label="内容列表"] .article-item')
    expect(row?.textContent).toContain('修订 r3')
    expect(title.value).toBe('留在本页的修改')
    expect(apiMock.mock.calls.filter(([, options]) => options?.method)).toHaveLength(1)
  })
  it('offers login recovery when a gateway wraps the login error in HTTP 200', async () => {
    await mount(); (host.querySelector('.article-item') as HTMLButtonElement).click(); await flush()
    apiMock.mockRejectedValueOnce(Object.assign(new Error('请登录'), {status:200,errorKey:'login_required'}))
    button('保存草稿').click(); await flush()
    expect(host.textContent).toContain('新标签页')
  })
  it('keeps draft edits on 401 and verifies the session before the user retries', async () => {
    await mount(); (host.querySelector('.article-item') as HTMLButtonElement).click(); await flush()
    const title = host.querySelector('[aria-label="文章标题"]') as HTMLTextAreaElement
    title.value = '保留未保存标题'; title.dispatchEvent(new Event('input', { bubbles: true })); await flush()
    apiMock.mockRejectedValueOnce(Object.assign(new Error('Unauthorized'), { status: 401 }))
    button('保存草稿').click(); await flush()
    expect(host.textContent).toContain('新标签页')
    expect(title.value).toBe('保留未保存标题')
    refreshSession.mockRejectedValueOnce(new Error('当前登录账号或单位已改变'))
    button('保存草稿').click(); await flush()
    expect(host.textContent).toContain('当前登录账号或单位已改变')
    expect(apiMock.mock.calls.filter(([, options]) => options?.method === 'PUT')).toHaveLength(1)
    refreshSession.mockResolvedValueOnce(undefined)
    button('保存草稿').click(); await flush()
    const writes = apiMock.mock.calls.filter(([, options]) => options?.method === 'PUT')
    expect(writes).toHaveLength(2)
    expect(JSON.parse(writes[1]![1].body).title).toBe('保留未保存标题')
  })
  it('keeps save method, route, revision and payload unchanged', async () => { await mount(); const row = host.querySelector('.article-item') as HTMLButtonElement; row.click(); await flush(); button('保存草稿').click(); await flush(); const call = apiMock.mock.calls.find(([,options]) => options?.method === 'PUT'); expect(call?.[0]).toBe('/articles/article-a'); expect(JSON.parse(call?.[1].body)).toEqual({ title: draft.title, summary: draft.summary, content: draft.content, kind: 'news', revision: 1, publicationVersion: 1 }) })
  it('uses live preview without manual preview or implicit backend requests', async () => { await mount(); (host.querySelector('.article-item') as HTMLButtonElement).click(); await flush(); expect(host.querySelector('[data-preview-state]')?.textContent).toContain('原始正文'); expect([...host.querySelectorAll('button')].some(item => ['预览','保存并预览'].includes(item.textContent?.trim() || ''))).toBe(false); const input=host.querySelector('[aria-label="文章标题"]') as HTMLTextAreaElement; input.value='实时编辑的新标题'; input.dispatchEvent(new Event('input',{bubbles:true})); await flush(); expect(apiMock.mock.calls.some(([,options]) => !!options?.method)).toBe(false) })
  it('does not send requests when a new article has no title', async () => { await mount(); button('新建消防资讯').click(); await flush(); button('保存草稿').click(); await flush(); expect(apiMock.mock.calls.some(([,options]) => !!options?.method)).toBe(false) })
  it('hides edit and publish controls for a read-only identity', async () => { await mount([]); (host.querySelector('.article-item') as HTMLButtonElement).click(); await flush(); expect([...host.querySelectorAll('button')].some(item => item.textContent === '保存草稿')).toBe(false); expect(button('发布').disabled).toBe(true); expect(host.querySelector('[aria-label="文章分类"]')).toBeNull() })
  it('clears dirty UI state and restores local content when switching to another article', async () => { await mount(); (host.querySelector('.article-item') as HTMLButtonElement).click(); await flush(); const input=host.querySelector('[aria-label="文章标题"]') as HTMLTextAreaElement; input.value='未保存的新标题'; input.dispatchEvent(new Event('input',{bubbles:true})); await flush(); expect(host.textContent).toContain('未保存'); ([...host.querySelectorAll('button')].find(item => item.textContent?.startsWith('内容列表')) as HTMLButtonElement).click(); await flush(); (host.querySelectorAll('.article-item')[1] as HTMLButtonElement).click(); await flush(); expect(host.querySelector('[data-preview-state]')?.getAttribute('data-preview-state')).toBe('local'); expect(host.querySelector('[data-preview-state]')?.textContent).toContain('原始正文'); expect(host.textContent).not.toContain('未保存') })

  it('retains the editor instance and unsaved title when entering and leaving focus mode', async () => {
    await mount()
    const input = host.querySelector('[aria-label="文章标题"]') as HTMLInputElement
    input.value = '未保存的新标题'; input.dispatchEvent(new Event('input', { bubbles: true })); await flush()
    const editor = host.querySelector('[data-editor]')
    button('专注编辑').click(); await flush()
    expect(host.querySelector('.content-workspace')?.classList.contains('is-focused')).toBe(true)
    expect(host.querySelector('[data-editor]')).toBe(editor)
    host.querySelector('.content-workspace')?.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true, cancelable: true })); await flush()
    expect(host.querySelector('.content-workspace')?.classList.contains('is-focused')).toBe(false)
    expect(host.querySelector('[data-editor]')).toBe(editor)
    expect(input.value).toBe('未保存的新标题')
    expect(apiMock.mock.calls.some(([, options]) => !!options?.method)).toBe(false)
  })

  it('gates the initial editor until a real enum is chosen, then focuses the title without creating a record', async () => {
    await mount()
    expect(host.querySelector('[data-editor]')).toBeNull()
    expect(button('保存草稿').disabled).toBe(true)
    expect(button('发布').disabled).toBe(true)
    button('新建固定宣导').click(); await flush()
    expect(host.querySelector('[data-editor]')).not.toBeNull()
    const title = host.querySelector('[aria-label="文章标题"]') as HTMLTextAreaElement
    expect(title.tagName).toBe('TEXTAREA'); expect(title.maxLength).toBe(200)
    expect(document.activeElement).toBe(title)
    expect((host.querySelector('[aria-label="文章分类"]') as HTMLSelectElement).value).toBe('notice')
    expect(apiMock.mock.calls.some(([,options]) => !!options?.method)).toBe(false)
  })
  it('keeps classification editable only on drafts and sends the original enum and revision fields', async () => {
    await mount(); (host.querySelector('.article-item') as HTMLButtonElement).click(); await flush()
    const select = host.querySelector('[aria-label="文章分类"]') as HTMLSelectElement
    select.value = 'notice'; select.dispatchEvent(new Event('change',{bubbles:true})); await flush()
    expect(button('发布').disabled).toBe(true)
    button('保存草稿').click(); await flush()
    const call=apiMock.mock.calls.find(([,options]) => options?.method === 'PUT')
    expect(JSON.parse(call?.[1].body)).toMatchObject({ kind: 'notice', revision:1, publicationVersion:1 })
  })
  it('keeps the existing document until the new-category dialog has a confirmed choice', async () => {
    await mount(); (host.querySelector('.article-item') as HTMLButtonElement).click(); await flush()
    const original = (host.querySelector('[aria-label="文章标题"]') as HTMLTextAreaElement).value
    button('新建').click(); await flush()
    expect(host.querySelector('[role="dialog"][aria-label="选择文章分类"]')).not.toBeNull()
    expect((host.querySelector('[aria-label="文章标题"]') as HTMLTextAreaElement).value).toBe(original)
    button('新建固定宣导').click(); await flush()
    expect(host.querySelector('[role="dialog"][aria-label="选择文章分类"]')).toBeNull()
    expect((host.querySelector('[aria-label="文章标题"]') as HTMLTextAreaElement).value).toBe('')
    expect((host.querySelector('[aria-label="文章分类"]') as HTMLSelectElement).value).toBe('notice')
  })
  it('preserves minute validation, revision payload and the second confirmation for scheduled publication', async () => {
    apiMock.mockImplementation(async (path: string, options?: RequestInit) => path.split('?')[0] === '/articles' && !options ? {items:[draft]} : path.endsWith('/schedule') ? {...draft,status:'scheduled'} : draft)
    await mount(); (host.querySelector('.article-item') as HTMLButtonElement).click(); await flush()
    button('定时发布').click(); await flush()
    const input=host.querySelector('[aria-label="预约发布时间（北京时间）"]') as HTMLInputElement
    input.value='2020-01-01T09:30'; input.dispatchEvent(new Event('input',{bubbles:true})); await flush()
    button('确认定时发布').click(); await flush()
    expect(apiMock.mock.calls.some(([,options]) => options?.method === 'POST')).toBe(false)
    input.value='2027-01-01T09:30'; input.dispatchEvent(new Event('input',{bubbles:true})); await flush()
    button('确认定时发布').click(); await flush()
    const call=apiMock.mock.calls.find(([path]) => path.endsWith('/schedule'))
    expect(JSON.parse(call?.[1].body)).toEqual({revision:1,publicationVersion:1,scheduledAt:'2027-01-01T09:30:00+08:00'})
  })

})


describe('pre-integration gap regressions', () => {
  it('keeps task records reachable on drafts without permitting a new send', async () => {
    await mount(['fire.content.edit', 'fire.content.publish', 'fire.content.send'])
    ;(host.querySelector('.article-item') as HTMLButtonElement).click(); await flush()
    expect(host.querySelector('[data-manual-send]')).not.toBeNull()
    expect(button('立即邑邑发送').disabled).toBe(true)
    expect(host.textContent).not.toContain('定时发送')
    expect(button('发送记录').disabled).toBe(false)
    button('发送记录').click(); await flush()
    expect(sendShowMock).toHaveBeenCalledWith('history')
    expect(apiMock.mock.calls.some(([path]) => path.includes('/yiyi/previews'))).toBe(false)
  })
  it('loads subsequent article pages without losing existing rows or duplicating overlaps', async () => {
    apiMock.mockImplementation(async (path: string) => path.includes('cursor=')
      ? { items: [{...draft,id:'article-b'}, {...draft,id:'article-c'}], hasMore: false, nextCursor: null }
      : { items: [draft,{...draft,id:'article-b'}], hasMore: true, nextCursor: 'next-page' })
    await mount()
    button('加载更多文章').click(); await flush()
    expect(apiMock).toHaveBeenCalledWith('/articles?cursor=next-page')
    expect(host.querySelectorAll('.article-item')).toHaveLength(3)
    expect([...host.querySelectorAll('button')].some(item => item.textContent?.trim() === '加载更多文章')).toBe(false)
  })
  it('preserves loaded rows when loading an additional page fails', async () => {
    apiMock.mockImplementation(async (path: string) => {
      if (path.includes('cursor=')) throw new Error('分页失败')
      return { items: [draft], hasMore: true, nextCursor: 'next-page' }
    })
    await mount(); button('加载更多文章').click(); await flush()
    expect(host.querySelectorAll('.article-item')).toHaveLength(1)
    expect(host.textContent).toContain('分页失败')
  })
  it('lets a sender open own task history before selecting a readable article',async()=>{
    await mount(['fire.content.send'])
    expect(button('发送记录').disabled).toBe(false)
    expect(button('立即邑邑发送').disabled).toBe(true)
    button('发送记录').click();await flush()
    expect(sendShowMock).toHaveBeenCalledWith('history')
  })

  it('refreshes a due publication without saving or sending and unlocks the original send gate', async () => {
    vi.useFakeTimers()
    const queued = { ...draft, status: 'scheduled', scheduledAt: '2026-11-27T05:21:00Z', publicationVersion: 2 }
    const formal = { ...queued, status: 'published', scheduledAt: null, publishedRevision: 1, publicationVersion: 3 }
    apiMock.mockImplementation(async (path: string) => path === '/articles/article-a' ? formal : { items: [queued] })
    await mount(['fire.content.edit','fire.content.publish','fire.content.send'])
    ;(host.querySelector('.article-item') as HTMLButtonElement).click(); await flush()
    expect(button('立即邑邑发送').disabled).toBe(true)
    expect(button('立即邑邑发送').querySelector('[data-disabled-reason]')?.getAttribute('data-disabled-reason')).toContain('仍在待发布')
    await vi.advanceTimersByTimeAsync(5000); await flush()
    expect(host.querySelector('.content-heading')?.textContent).toContain('已发布')
    expect(button('立即邑邑发送').disabled).toBe(false)
    expect(apiMock.mock.calls.some(([, options]) => !!options?.method)).toBe(false)
  })
  it('ignores a late publication response after switching documents', async () => {
    vi.useFakeTimers()
    const queued = { ...draft, status: 'scheduled', publicationVersion: 2 }
    let complete: (value: unknown) => void = () => {}
    apiMock.mockImplementation((path: string) => path === '/articles/article-a' ? new Promise(resolve => { complete = resolve }) : Promise.resolve({ items: [queued, { ...draft, id: 'article-b', title: '另一篇草稿' }] }))
    await mount(); (host.querySelector('.article-item') as HTMLButtonElement).click(); await flush()
    vi.advanceTimersByTime(5000); await flush()
    ;([...host.querySelectorAll('button')].find(item => item.textContent?.startsWith('内容列表')) as HTMLButtonElement).click(); await flush()
    ;(host.querySelectorAll('.article-item')[1] as HTMLButtonElement).click(); await flush()
    complete({ ...queued, status: 'published', publicationVersion: 3 }); await flush()
    expect((host.querySelector('[aria-label="文章标题"]') as HTMLTextAreaElement).value).toBe('另一篇草稿')
    expect(host.querySelector('.content-heading')?.textContent).toContain('草稿')
  })
  it('never polls over an unsaved draft or changes its contents', async () => {
    vi.useFakeTimers()
    await mount(); (host.querySelector('.article-item') as HTMLButtonElement).click(); await flush()
    const title = host.querySelector('[aria-label="文章标题"]') as HTMLTextAreaElement
    title.value = '保留尚未保存的标题'; title.dispatchEvent(new Event('input', { bubbles: true })); await flush()
    await vi.advanceTimersByTimeAsync(10000); await flush()
    expect(title.value).toBe('保留尚未保存的标题')
    expect(apiMock.mock.calls.some(([path]) => path === '/articles/article-a')).toBe(false)
  })
  it('explains disabled new and editing controls without bypassing permissions', async () => {
    await mount([])
    const create = button('新建')
    expect(create.disabled).toBe(true)
    expect(create.closest('[data-disabled-reason]')?.getAttribute('data-disabled-reason')).toContain('没有内容编辑权限')
    create.click(); await flush()
    expect(apiMock.mock.calls.some(([, options]) => !!options?.method)).toBe(false)
  })


  it('animates only the existing property sidebar and preserves unsaved fields and editor when collapsed', async () => {
    await mount()
    const input = host.querySelector('[aria-label="文章标题"]') as HTMLTextAreaElement
    input.value = '折叠时保留的草稿'; input.dispatchEvent(new Event('input', { bubbles:true })); await flush()
    const editor = host.querySelector('[data-editor]'), requests = apiMock.mock.calls.length
    button('折叠文章属性').click(); await flush()
    expect(host.querySelector('.properties-column')?.classList.contains('is-collapsed')).toBe(true)
    expect(host.querySelector('.properties-column')?.hasAttribute('inert')).toBe(true)
    expect(document.activeElement).toBe(button('展开文章属性'))
    button('展开文章属性').click(); await flush()
    expect(host.querySelector('[aria-label="文章标题"]')).toBe(input)
    expect(input.value).toBe('折叠时保留的草稿')
    expect(host.querySelector('[data-editor]')).toBe(editor)
    expect(apiMock.mock.calls.length).toBe(requests)
  })

})
