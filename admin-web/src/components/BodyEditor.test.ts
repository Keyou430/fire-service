// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { createApp, h, nextTick, reactive } from 'vue'
const messageBoxes = vi.hoisted(() => ({ confirm: vi.fn(), prompt: vi.fn() }))
const mediaApi = vi.hoisted(() => vi.fn())
vi.mock('../api', () => ({ api: mediaApi }))
vi.mock('element-plus', async importOriginal => { const actual = await importOriginal<typeof import('element-plus')>(); return { ...actual, ElMessageBox: messageBoxes } })
import BodyEditor from './BodyEditor.vue'
import type { Editor } from '@tiptap/vue-3'
type EditorApi = { insertCase(): Promise<void>; getContent(): string; isUploading(): boolean; imageResult(event: Event): void; videoResult(event: Event): void }
let app: ReturnType<typeof createApp>, host: HTMLDivElement, previews: string[], errors: string[]
let editorState: { modelValue: string; resetKey: number; disabled: boolean; articleId?: string }
async function mount(initial = '<p></p>', refreshImageSession?: () => Promise<void>, resolveImage?: (source: string) => Promise<string>, resolveVideo?: (source: string) => Promise<string>) {
  previews = []; errors = []; editorState = reactive({ modelValue: initial, resetKey: 0, disabled: false })
  host = document.createElement('div'); document.body.append(host)
  let instance!: EditorApi
  app = createApp({ render: () => h(BodyEditor, { ...editorState, refreshImageSession, resolveImage, resolveVideo, ref: (value: unknown) => { instance = value as EditorApi }, onPreview: (value: string) => previews.push(value), onError: (value: string) => errors.push(value) }) })
  app.mount(host); await nextTick(); return instance
}
function linkButton() { const button = [...host.querySelectorAll('button')].find(value => value.textContent?.trim() === '链接'); if (!button) throw new Error('Link button missing'); return button }
async function clickLink() { linkButton().click(); await nextTick() }
beforeEach(() => { mediaApi.mockReset(); messageBoxes.confirm.mockReset().mockResolvedValue('confirm'); messageBoxes.prompt.mockReset(); vi.useFakeTimers(); Range.prototype.getBoundingClientRect = () => new DOMRect(); Range.prototype.getClientRects = () => [] as unknown as DOMRectList; HTMLElement.prototype.scrollIntoView = vi.fn(); vi.stubGlobal('ResizeObserver', class { observe() {} unobserve() {} disconnect() {} }) })
afterEach(() => { app?.unmount(); host?.remove(); vi.useRealTimers(); vi.restoreAllMocks(); vi.unstubAllGlobals() })
describe('localized editor preview scheduling', () => {
  it('publishes initial content immediately and document edits after the trailing delay', async () => { const editor = await mount(); expect(previews[0]).toBe('<p></p>'); const count = previews.length; await editor.insertCase(); expect(editor.getContent()).toContain('事故经过'); expect(previews).toHaveLength(count); await vi.advanceTimersByTimeAsync(249); expect(previews).toHaveLength(count); await vi.advanceTimersByTimeAsync(1); expect(previews.at(-1)).toContain('事故经过') })
  it('flushes continuous editing at the maximum wait and removes pending work on unmount', async () => { const editor = await mount(); const initial = previews.length; for (let i = 0; i < 5; i++) { await editor.insertCase(); await vi.advanceTimersByTimeAsync(200) } expect(previews.length).toBeGreaterThan(initial); await editor.insertCase(); const count = previews.length; app.unmount(); await vi.advanceTimersByTimeAsync(1200); expect(previews).toHaveLength(count) })
  it('uses the longer trailing delay for a large document', async () => { const editor = await mount('<p>' + '长'.repeat(50_001) + '</p>'); const initial = previews.length; await editor.insertCase(); await vi.advanceTimersByTimeAsync(599); expect(previews).toHaveLength(initial); await vi.advanceTimersByTimeAsync(1); expect(previews.length).toBeGreaterThan(initial) })

})

describe('link editing dialog', () => {
  it('asks for a text cursor when a list paragraph is selected as a whole node', async () => {
    const editor = await mount('<ul><li><p>列表文字</p></li></ul>')
    const instance = (host.querySelector('.tiptap') as HTMLElement & { editor: Editor }).editor
    instance.commands.setNodeSelection(2)
    const original = editor.getContent()
    await clickLink()
    expect(messageBoxes.prompt).not.toHaveBeenCalled()
    expect(errors.at(-1)).toContain('文字')
    expect(editor.getContent()).toBe(original)
  })
  it('inserts a visible link when the cursor has no selected text', async () => {
    const href = 'https://example.test/read'
    messageBoxes.prompt.mockResolvedValue({ value: href })
    const editor = await mount(); await clickLink()
    const result = document.createElement('div'); result.innerHTML = editor.getContent()
    expect(result.querySelector('a')?.getAttribute('href')).toBe(href)
    expect(result.querySelector('a')?.textContent).toBe(href)
  })
  it('uses the application prompt and prevents a second dialog while it is open', async () => {
    const nativePrompt = vi.spyOn(window, 'prompt')
    let cancel!: (reason: string) => void
    messageBoxes.prompt.mockReturnValue(new Promise((_, reject) => { cancel = reject }))
    await mount('<p>测试文字</p>'); await clickLink(); linkButton().click()
    expect(nativePrompt).not.toHaveBeenCalled(); expect(messageBoxes.prompt).toHaveBeenCalledTimes(1); expect(linkButton().disabled).toBe(true)
    cancel('cancel'); await nextTick(); await nextTick()
    expect(linkButton().disabled).toBe(false); expect(errors).toEqual([])
  })
  it('updates the existing link while preserving its text', async () => {
    messageBoxes.prompt.mockResolvedValue({ value: ' https://new.example.test/read ', action: 'confirm' })
    const editor = await mount('<p><a href="https://old.example.test/read">阅读资料</a></p>'); await clickLink()
    expect(messageBoxes.prompt.mock.calls[0]?.[2].inputValue).toBe('https://old.example.test/read')
    expect(editor.getContent()).toContain('href="https://new.example.test/read"'); expect(editor.getContent()).toContain('阅读资料'); expect(errors).toEqual([])
  })
  it('removes a link for an empty address without removing its text', async () => {
    messageBoxes.prompt.mockResolvedValue({ value: '  ', action: 'confirm' })
    const editor = await mount('<p><a href="https://old.example.test/read">阅读资料</a></p>'); await clickLink()
    expect(editor.getContent()).toBe('<p>阅读资料</p>'); expect(errors).toEqual([])
  })
  it('keeps the original link when cancelled', async () => {
    messageBoxes.prompt.mockRejectedValue('cancel')
    const editor = await mount('<p><a href="https://old.example.test/read">阅读资料</a></p>'), original = editor.getContent(); await clickLink()
    expect(editor.getContent()).toBe(original); expect(errors).toEqual([])
  })
  it('does not apply a delayed confirmation to another article', async () => {
    let confirm!: (value: { value: string; action: string }) => void
    messageBoxes.prompt.mockReturnValue(new Promise(resolve => { confirm = resolve }))
    const editor = await mount('<p>第一篇</p>'); await clickLink()
    editorState.modelValue = '<p>另一篇文章</p>'; editorState.resetKey++; await nextTick()
    confirm({ value: 'https://example.test/read', action: 'confirm' }); await nextTick(); await nextTick()
    expect(editor.getContent()).toBe('<p>另一篇文章</p>'); expect(errors).toEqual([])
  })
  it('does not modify content when it becomes read-only while the dialog is open', async () => {
    let confirm!: (value: { value: string; action: string }) => void
    messageBoxes.prompt.mockReturnValue(new Promise(resolve => { confirm = resolve }))
    const editor = await mount('<p><a href="https://old.example.test/read">阅读资料</a></p>'), original = editor.getContent(); await clickLink()
    editorState.disabled = true; await nextTick()
    confirm({ value: 'https://new.example.test/read', action: 'confirm' }); await nextTick(); await nextTick()
    expect(editor.getContent()).toBe(original); expect(errors).toEqual([])
  })
})

describe('historical image recovery', () => {
  const source = '/api/fire/admin/v1/article-media/' + 'a'.repeat(32)
  const grant = location.origin + '/api/fire/files/' + 'b'.repeat(43)
  const flush = async () => { for (let i = 0; i < 8; i++) await Promise.resolve(); await nextTick() }

  it('loads a failed historical image through a scoped URL without changing saved content', async () => {
    const resolve = vi.fn().mockResolvedValue(grant)
    const editor = await mount('<p>历史正文</p><img src="' + source + '">', undefined, resolve)
    const img = host.querySelector<HTMLImageElement>('.tiptap img')!, original = editor.getContent()
    img.dispatchEvent(new Event('error')); await flush()
    expect(resolve).toHaveBeenCalledWith(source)
    expect(img.srcset).toBe(grant)
    img.dispatchEvent(new Event('load')); await flush()
    expect(host.textContent).not.toContain('重新加载图片')
    expect(editor.getContent()).toBe(original)
    expect(editor.getContent()).not.toContain('/api/fire/files/')
    expect(mediaApi).not.toHaveBeenCalled()
  })

  it('renews a failed fallback only after an explicit retry and releases display overrides', async () => {
    const latest = location.origin + '/api/fire/files/' + 'c'.repeat(43)
    const resolve = vi.fn().mockResolvedValueOnce(grant).mockResolvedValue(latest)
    await mount('<img src="' + source + '">', undefined, resolve)
    const img = host.querySelector<HTMLImageElement>('.tiptap img')!
    img.dispatchEvent(new Event('error')); await flush()
    img.dispatchEvent(new Event('error')); await flush()
    expect(resolve).toHaveBeenCalledTimes(1)
    const retry = [...host.querySelectorAll('button')].find(button => button.textContent?.trim() === '重新加载图片')!
    retry.click(); await flush()
    expect(img.srcset).toBe(latest)
    expect(resolve).toHaveBeenCalledTimes(2)
    editorState.modelValue = '<p>另一篇</p>'; editorState.resetKey++; await flush()
    expect(img.hasAttribute('srcset')).toBe(false)
  })

  it('ignores a delayed image response after switching articles', async () => {
    let finish!: (url: string) => void
    const resolve = vi.fn().mockReturnValue(new Promise<string>(value => { finish = value }))
    await mount('<img src="' + source + '">', undefined, resolve)
    host.querySelector('.tiptap img')!.dispatchEvent(new Event('error')); await flush()
    expect(resolve).toHaveBeenCalledWith(source)
    editorState.modelValue = '<p>另一篇</p><img src="/api/fire/admin/v1/article-media/' + 'd'.repeat(32) + '">'; editorState.resetKey++; await flush()
    finish(grant); await flush()
    expect(host.querySelector<HTMLImageElement>('.tiptap img')!.srcset).toBe('')
  })

  it('rejects an untrusted fallback URL instead of displaying it', async () => {
    await mount('<img src="' + source + '">', undefined, vi.fn().mockResolvedValue('https://outside.test/image.png'))
    const img = host.querySelector<HTMLImageElement>('.tiptap img')!
    img.dispatchEvent(new Event('error')); await flush()
    expect(img.srcset).toBe('')
    expect(host.textContent).toContain('图片备用地址无效')
  })

  it.each(['success-first', 'failure-first'])('keeps the remaining image failure (%s)', async order => {
    let rejectFirst!: (error: Error) => void, finishSecond!: (url: string) => void
    const resolve = vi.fn().mockReturnValueOnce(new Promise<string>((_, reject) => { rejectFirst = reject }))
      .mockReturnValueOnce(new Promise<string>(done => { finishSecond = done }))
    const editor = await mount('<img src="' + source + '">', undefined, resolve)
    const original = host.querySelector<HTMLImageElement>('.tiptap img')!
    const preview = document.createElement('img'); preview.src = source; host.append(preview)
    preview.addEventListener('error', event => editor.imageResult(event))
    preview.addEventListener('load', event => editor.imageResult(event))
    original.dispatchEvent(new Event('error')); preview.dispatchEvent(new Event('error')); await flush()
    if (order === 'failure-first') { rejectFirst(new Error('服务器原图暂不可用')); await flush() }
    finishSecond(grant); await flush(); preview.dispatchEvent(new Event('load')); await flush()
    if (order === 'success-first') { rejectFirst(new Error('服务器原图暂不可用')); await flush() }
    expect(host.textContent).toContain('服务器原图暂不可用')
    const retry = [...host.querySelectorAll('button')].find(button => button.textContent?.trim() === '重新加载图片')
    expect(retry).toBeDefined(); expect(retry!.disabled).toBe(false)
  })
})

describe('article video uploads', () => {
  const flush = async () => { for (let i = 0; i < 8; i++) await Promise.resolve(); await nextTick() }
  it('recovers video playback without saving the short-lived source into the document', async () => {
    const source = '/api/fire/admin/v1/article-media/' + 'a'.repeat(32)
    const playback = location.origin + '/api/fire/files/' + 'b'.repeat(43)
    const resolve = vi.fn().mockResolvedValue(playback)
    vi.spyOn(HTMLMediaElement.prototype, 'load').mockImplementation(() => {})
    const editor = await mount('<p>视频正文</p><video src="' + source + '"></video>', undefined, undefined, resolve)
    const video = host.querySelector<HTMLVideoElement>('.tiptap video')!, saved = editor.getContent()
    video.dispatchEvent(new Event('error')); await flush()
    expect(resolve).toHaveBeenCalledWith(source)
    expect(video.getAttribute('src')).toBe(playback)
    expect(video.load).toHaveBeenCalled()
    video.dispatchEvent(new Event('loadedmetadata')); await flush()
    expect(host.textContent).not.toContain('重新加载视频')
    expect(editor.getContent()).toBe(saved)
    expect(editor.getContent()).not.toContain('/api/fire/files/')
  })

  it('shows a persistent playback error and renews only when requested', async () => {
    const source = '/api/fire/admin/v1/article-media/' + 'a'.repeat(32)
    const resolve = vi.fn().mockResolvedValue(location.origin + '/api/fire/files/' + 'b'.repeat(43))
    vi.spyOn(HTMLMediaElement.prototype, 'load').mockImplementation(() => {})
    await mount('<video src="' + source + '"></video>', undefined, undefined, resolve)
    const video = host.querySelector<HTMLVideoElement>('.tiptap video')!
    video.dispatchEvent(new Event('error')); await flush()
    video.dispatchEvent(new Event('error')); await flush()
    expect(resolve).toHaveBeenCalledTimes(1)
    expect(host.textContent).toContain('视频读取或解码失败')
    const retry = [...host.querySelectorAll('button')].find(button => button.textContent?.trim() === '重新加载视频')!
    expect(retry).toBeDefined(); retry.click(); await flush()
    expect(resolve).toHaveBeenCalledTimes(2)
  })

  it('ignores video playback responses after switching articles', async () => {
    let finish!: (url: string) => void
    const resolve = vi.fn().mockReturnValue(new Promise<string>(done => { finish = done }))
    vi.spyOn(HTMLMediaElement.prototype, 'load').mockImplementation(() => {})
    await mount('<video src="/api/fire/admin/v1/article-media/' + 'a'.repeat(32) + '"></video>', undefined, undefined, resolve)
    host.querySelector('video')!.dispatchEvent(new Event('error')); await flush()
    expect(resolve).toHaveBeenCalledTimes(1)
    const next = '/api/fire/admin/v1/article-media/' + 'c'.repeat(32)
    editorState.modelValue = '<video src="' + next + '"></video>'; editorState.resetKey++; await flush()
    finish(location.origin + '/api/fire/files/' + 'b'.repeat(43)); await flush()
    expect(host.querySelector('video')!.getAttribute('src')).toBe(next)
  })

  async function selectVideo(file: File) { const input = host.querySelector<HTMLInputElement>('[aria-label="上传正文视频"]')!; Object.defineProperty(input, 'files', { configurable: true, value: [file] }); input.dispatchEvent(new Event('change', { bubbles: true })); await nextTick(); await nextTick() }
  const uploaded = { id: 'a'.repeat(32), previewUrl: '/api/fire/admin/v1/article-media/' + 'a'.repeat(32), width: 320, height: 180 }
  it('uploads MP4 through the new endpoint and inserts a controlled video node', async () => {
    mediaApi.mockResolvedValue(uploaded)
    const editor = await mount('<p>正文</p>'); await selectVideo(new File(['test bytes'], 'sample.mp4', { type: 'video/mp4' }))
    expect(mediaApi.mock.calls[0]?.[0]).toBe('/article-videos'); expect(mediaApi.mock.calls[0]?.[1].body).toBeInstanceOf(FormData)
    expect(editor.getContent()).toContain('<video'); expect(editor.getContent()).toContain(uploaded.previewUrl); expect(editor.getContent()).toContain('controls'); expect(editor.isUploading()).toBe(false)
  })
  it('rejects non-MP4 and oversized files before making a request', async () => {
    await mount(); await selectVideo(new File(['test'], 'sample.avi'))
    const large = new File(['test'], 'large.mp4'); Object.defineProperty(large, 'size', { value: 51 * 1024 * 1024 }); await selectVideo(large)
    expect(mediaApi).not.toHaveBeenCalled(); expect(errors).toHaveLength(2)
  })
  it('keeps a pending upload out of a different article', async () => {
    let finish!: (value: typeof uploaded) => void
    mediaApi.mockReturnValue(new Promise(resolve => { finish = resolve }))
    const editor = await mount('<p>第一篇</p>'); await selectVideo(new File(['test'], 'sample.mp4'))
    expect(editor.isUploading()).toBe(true)
    editorState.modelValue = '<p>另一篇</p>'; editorState.resetKey++; await nextTick()
    finish(uploaded); await nextTick(); await nextTick()
    expect(editor.getContent()).toBe('<p>另一篇</p>'); expect(editor.isUploading()).toBe(false)
  })
  it('preserves saved video nodes when opening existing content', async () => {
    const editor = await mount('<p>视频</p><video src="/api/fire/media/' + uploaded.id + '" controls></video>')
    expect(editor.getContent()).toContain('<video'); expect(editor.getContent()).toContain('/api/fire/media/' + uploaded.id)
  })
})


describe('single image or video attachment', () => {
  // jsdom未提供ClipboardEvent；仅补齐测试环境，真实浏览器仍使用原生粘贴事件。
  beforeEach(() => { vi.stubGlobal('ClipboardEvent', class extends Event {}) })
  const image = '<img src="/api/fire/media/' + 'a'.repeat(32) + '">'
  const video = '<video src="/api/fire/media/' + 'b'.repeat(32) + '"></video>'
  const uploaded = { id: 'c'.repeat(32), previewUrl: '/api/fire/admin/v1/article-media/' + 'c'.repeat(32), width: 320, height: 180 }
  const input = (kind: string) => host.querySelector<HTMLInputElement>('[aria-label="上传正文' + kind + '"]')!
  const instance = () => (host.querySelector('.tiptap') as HTMLElement & { editor: Editor }).editor
  async function select(kind: string, files: File[]) {
    Object.defineProperty(input(kind), 'files', { configurable: true, value: files })
    input(kind).dispatchEvent(new Event('change', { bubbles: true })); await nextTick(); await nextTick()
  }
  const imageFile = () => new File(['image'], 'one.png', { type: 'image/png' })
  const videoFile = () => new File(['video'], 'one.mp4', { type: 'video/mp4' })

  it('uploads one image and disables both upload entries', async () => {
    mediaApi.mockResolvedValue(uploaded)
    const editor = await mount('<p>正文</p>'); await select('图片', [imageFile()])
    expect(mediaApi.mock.calls[0]?.[0]).toBe('/article-media')
    expect(editor.getContent().match(/<img/g)).toHaveLength(1)
    expect(input('图片').disabled).toBe(true); expect(input('视频').disabled).toBe(true)
    expect(host.textContent).toContain('如需更换，请先选中并删除')
  })
  it('retries the failed image in place without modifying the saved attachment or uploading twice', async () => {
    mediaApi.mockResolvedValue(uploaded)
    const editor = await mount('<p>现场</p>'); await select('图片', [imageFile()])
    const img = host.querySelector<HTMLImageElement>('.tiptap img')!, saved = editor.getContent()
    img.dispatchEvent(new Event('error')); await nextTick()
    const retry = [...host.querySelectorAll('button')].find(button => button.textContent?.trim() === '重新加载图片')
    expect(retry).toBeDefined()
    const set = vi.spyOn(img, 'setAttribute')
    retry!.click()
    expect(set).toHaveBeenCalledWith('src', uploaded.previewUrl)
    img.dispatchEvent(new Event('load')); await nextTick()
    expect(host.textContent).not.toContain('重新加载图片')
    expect(editor.getContent()).toBe(saved); expect(mediaApi).toHaveBeenCalledTimes(1)
  })
  it('rechecks the session before reloading a previously published image', async () => {
    const verify = vi.fn().mockRejectedValueOnce(Object.assign(new Error('请登录'), {status: 401})).mockResolvedValue(undefined)
    await mount('<img src="' + uploaded.previewUrl + '">', verify)
    const img = host.querySelector<HTMLImageElement>('.tiptap img')!
    img.dispatchEvent(new Event('error')); await nextTick()
    const set = vi.spyOn(img, 'setAttribute')
    const retry = [...host.querySelectorAll('button')].find(b => b.textContent?.trim() === '重新加载图片')!
    retry.click(); await nextTick(); await nextTick()
    expect(verify).toHaveBeenCalledTimes(1)
    expect(set).not.toHaveBeenCalledWith('src', uploaded.previewUrl)
    expect(host.textContent).toContain('新标签页')
    retry.click(); await nextTick(); await nextTick()
    expect(set).toHaveBeenCalledWith('src', uploaded.previewUrl)
  })
  it('uses the selected file only for display after a read failure and releases it on article change', async () => {
    const create = vi.fn(() => 'blob:local-preview'), revoke = vi.fn()
    vi.stubGlobal('URL', class extends URL { static createObjectURL = create; static revokeObjectURL = revoke })
    mediaApi.mockResolvedValue(uploaded)
    const file = imageFile(), editor = await mount(); await select('图片', [file])
    const img = host.querySelector<HTMLImageElement>('.tiptap img')!
    expect(create).not.toHaveBeenCalled()
    img.dispatchEvent(new Event('error')); await nextTick()
    expect(create).toHaveBeenCalledWith(file)
    expect(img.srcset).toBe('blob:local-preview')
    expect(editor.getContent()).toContain(uploaded.previewUrl)
    expect(editor.getContent()).not.toContain('blob:')
    img.dispatchEvent(new Event('error')); await nextTick()
    expect(create).toHaveBeenCalledTimes(1)
    editorState.modelValue = '<p>下一篇</p>'; editorState.resetKey++; await nextTick()
    expect(revoke).toHaveBeenCalledWith('blob:local-preview')
  })
  it('keeps the uploaded file available if the saved revision reloads the same image', async () => {
    const revoke = vi.fn()
    vi.stubGlobal('URL', class extends URL { static createObjectURL = () => 'blob:saved-preview'; static revokeObjectURL = revoke })
    mediaApi.mockResolvedValue(uploaded)
    const editor = await mount(); await select('图片', [imageFile()])
    host.querySelector('.tiptap img')!.dispatchEvent(new Event('error')); await nextTick()
    editorState.modelValue = editor.getContent(); editorState.resetKey++; await nextTick()
    const img = host.querySelector<HTMLImageElement>('.tiptap img')!
    img.dispatchEvent(new Event('error')); await nextTick()
    expect(img.srcset).toBe('blob:saved-preview')
    expect(revoke).not.toHaveBeenCalled()
    expect(editor.getContent()).not.toContain('blob:')
    editorState.modelValue = '<p>另一张图</p><img src="/api/fire/admin/v1/article-media/' + 'd'.repeat(32) + '">'
    editorState.resetKey++; await nextTick()
    expect(revoke).toHaveBeenCalledWith('blob:saved-preview')
    const other = host.querySelector<HTMLImageElement>('.tiptap img')!
    other.dispatchEvent(new Event('error')); await nextTick()
    expect(other.srcset).toBe('')
  })
  it('releases the selected local file when a different article references the same media', async () => {
    const revoke = vi.fn()
    vi.stubGlobal('URL', class extends URL { static createObjectURL = () => 'blob:article-a'; static revokeObjectURL = revoke })
    mediaApi.mockResolvedValue(uploaded)
    const editor = await mount(); editorState.articleId = 'article-a'; await nextTick()
    await select('图片', [imageFile()])
    host.querySelector('.tiptap img')!.dispatchEvent(new Event('error')); await nextTick()
    editorState.modelValue = editor.getContent(); editorState.articleId = 'article-b'; editorState.resetKey++; await nextTick()
    expect(revoke).toHaveBeenCalledWith('blob:article-a')
    const img = host.querySelector<HTMLImageElement>('.tiptap img')!
    img.dispatchEvent(new Event('error')); await nextTick()
    expect(img.srcset).toBe('')
  })
  it.each([['图片', image], ['视频', video]])('locks both entries for an existing %s and rejects a forged change event', async (_kind, html) => {
    const editor = await mount('<p>已存正文</p>' + html), original = editor.getContent()
    expect(input('图片').disabled).toBe(true); expect(input('视频').disabled).toBe(true)
    await select('视频', [videoFile()])
    expect(mediaApi).not.toHaveBeenCalled(); expect(editor.getContent()).toBe(original)
    expect(errors.at(-1)).toContain('最多一个附件')
  })
  it('rejects a forged multiple-file selection without sending a request', async () => {
    const editor = await mount(); await select('图片', [imageFile(), imageFile()])
    expect(mediaApi).not.toHaveBeenCalled(); expect(editor.getContent()).not.toContain('<img')
    expect(errors).toHaveLength(1)
  })
  it('locks both upload entries during upload and prevents a concurrent request', async () => {
    let finish!: (value: typeof uploaded) => void
    mediaApi.mockReturnValue(new Promise(resolve => { finish = resolve }))
    const editor = await mount(); await select('图片', [imageFile()])
    expect(input('图片').disabled).toBe(true); expect(input('视频').disabled).toBe(true)
    await select('视频', [videoFile()]); expect(mediaApi).toHaveBeenCalledTimes(1)
    finish(uploaded); await nextTick(); await nextTick()
    expect(editor.getContent()).toContain('<img'); expect(editor.isUploading()).toBe(false)
  })
  it('does not append a pending upload after an attachment was pasted', async () => {
    let finish!: (value: typeof uploaded) => void
    mediaApi.mockReturnValue(new Promise(resolve => { finish = resolve }))
    const editor = await mount(); await select('视频', [videoFile()])
    instance().view.pasteHTML(image); await nextTick()
    finish(uploaded); await nextTick(); await nextTick()
    expect(editor.getContent().match(/<img/g)).toHaveLength(1); expect(editor.getContent()).not.toContain('<video')
    expect(errors.at(-1)).toContain('最多一个附件')
  })
  it('allows replacing a deleted image with one video', async () => {
    mediaApi.mockResolvedValue(uploaded)
    const editor = await mount('<p>正文</p>' + image)
    instance().commands.selectAll(); instance().commands.deleteSelection(); await nextTick()
    expect(input('图片').disabled).toBe(false); expect(input('视频').disabled).toBe(false)
    await select('视频', [videoFile()])
    expect(editor.getContent()).not.toContain('<img'); expect(editor.getContent().match(/<video/g)).toHaveLength(1)
    instance().commands.undo(); await nextTick()
    expect(editor.getContent()).not.toContain('<video')
    instance().commands.redo(); await nextTick()
    expect(editor.getContent().match(/<video/g)).toHaveLength(1)
  })
  it.each([image + image, image + video])('rejects multiple pasted nodes including duplicate media', async html => {
    const editor = await mount('<p>保留正文</p>'), original = editor.getContent()
    instance().view.pasteHTML(html); await nextTick()
    expect(editor.getContent()).toBe(original); expect(errors.at(-1)).toContain('最多一个附件')
  })
  it('allows one pasted attachment but blocks another attachment or a drop transaction', async () => {
    const editor = await mount('<p>正文</p>')
    instance().view.pasteHTML(image); await nextTick(); const original = editor.getContent()
    instance().view.pasteHTML(video); await nextTick()
    const dropped = instance().schema.nodes.video!.create({ src: '/api/fire/media/' + 'd'.repeat(32) })
    instance().view.dispatch(instance().state.tr.insert(instance().state.doc.content.size, dropped).setMeta('uiEvent', 'drop')); await nextTick()
    expect(editor.getContent()).toBe(original); expect(errors).toHaveLength(2)
  })
  it('preserves historical attachments, permits removal, and blocks undo restoring multiple nodes', async () => {
    const editor = await mount('<p>历史正文</p>' + image + image)
    expect(editor.getContent().match(/<img/g)).toHaveLength(2); expect(host.textContent).toContain('历史正文含多个附件')
    instance().commands.insertContent('整理历史文字'); await nextTick()
    expect(editor.getContent()).toContain('整理历史文字'); expect(errors).toEqual([])
    const doc = instance().state.doc; let last = 0
    doc.descendants((node, position) => { if (node.type.name === 'image') last = position })
    instance().view.dispatch(instance().state.tr.delete(last, last + 1)); await nextTick()
    expect(editor.getContent().match(/<img/g)).toHaveLength(1)
    instance().commands.undo(); await nextTick()
    expect(editor.getContent().match(/<img/g)).toHaveLength(1); expect(errors.at(-1)).toContain('最多一个附件')
  })
  it('loads historical multi-attachment content on article change without silently deleting it', async () => {
    const editor = await mount('<p>另一篇</p>')
    editorState.modelValue = '<p>历史正文</p>' + image + video; editorState.resetKey++; await nextTick()
    expect(editor.getContent()).toContain('<img'); expect(editor.getContent()).toContain('<video')
    expect(host.textContent).toContain('历史正文含多个附件'); expect(errors).toEqual([])
  })
})
