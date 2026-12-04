// @vitest-environment jsdom
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { createApp, h, nextTick, reactive } from 'vue'
const { apiMock, operationIdMock } = vi.hoisted(() => ({ apiMock: vi.fn(), operationIdMock: vi.fn() }))
vi.mock('../api', () => ({ ApiError: class ApiError extends Error {}, api: apiMock, json: (method: string, body: unknown) => ({ method, body: JSON.stringify(body) }) }))
vi.mock('../operationId', () => ({ createOperationId: operationIdMock }))
vi.mock('element-plus', async () => {
  const { defineComponent, h } = await import('vue')
  return {
    ElTooltip: defineComponent({ setup(_, { slots, attrs }) { return () => h('span', attrs, slots.default?.()) } }),
    ElButton: defineComponent({ props: ['disabled', 'loading'], emits: ['click'], setup(props, { slots, emit }) { return () => h('button', { disabled: props.disabled || props.loading, onClick: () => emit('click') }, slots.default?.()) } }),
    ElDialog: defineComponent({ props: ['modelValue', 'title'], setup(props, { slots }) { return () => props.modelValue ? h('section', { role: 'dialog', 'aria-label': props.title }, [slots.default?.(), slots.footer?.()]) : null } }),
    ElAlert: defineComponent({ props: ['title'], setup(props) { return () => h('p', props.title) } }),
    ElEmpty: defineComponent({ props: ['description'], setup(props) { return () => h('p', props.description) } })
  }
})
import ManualYiyiSend from './ManualYiyiSend.vue'
import { ApiError, type Article } from '../api'

let app: ReturnType<typeof createApp>, host: HTMLDivElement
const article = { id: 'a', title: '消防提醒', kind: 'news', content: '<p>正文</p>', summary: '', revision: 1, publishedRevision: 2, publicationVersion: 3, status: 'published', publishedAt: null, publicationBatch: 'batch', scheduledAt: null, publicationReason: '' } as Article
const capability = { available: true, reason: '', recipientPolicy: 'configured', immediateOnly: true }
const preview = { id: 'preview-a', articleId: 'a', title: '上游核对标题', publishedRevision: 2, publicationVersion: 3, scope: 'configured', scopeLabel: '后端固定接收人', textCodePoints: 42, notificationText: '服务端整理文字', attachmentType: 'image', messageCount: 2, totalCount: null, eligibleCount: null, unboundCount: null, expiresAt: '2027-01-01T00:00:00Z' }
const task = { id: 'task-a', articleId: 'a', title: article.title, publishedRevision: 2, publicationVersion: 3, scopeLabel: '后端固定接收人', totalCount: null, eligibleCount: null, unboundCount: null, status: 'unknown', scheduledAt: null, startedAt: null, acceptedCount: 0, failedCount: 0, unknownCount: 0, reason: '', createdAt: '2026-12-03T00:00:00Z', providerTaskId: 'provider-a', notifyAccounts: null, notifyOk: null, notifyFail: null, deliveryMayBePartial: true, upstreamQueryAvailable: false }
type Mode = 'immediate' | 'schedule' | 'history'
type Sender = { show: (mode: Mode) => Promise<void> }
async function flush() { for (let i = 0; i < 8; i++) await Promise.resolve(); await nextTick() }
function hasButton(text: string) { return [...host.querySelectorAll('button')].some(item => item.textContent?.trim() === text) }
function button(text: string) { const value = [...host.querySelectorAll('button')].find(item => item.textContent?.trim() === text); if (!value) throw Error('Missing button ' + text); return value }
function deferred<T>() {
  let resolve!: (value: T) => void
  const promise = new Promise<T>(done => { resolve = done })
  return { promise, resolve }
}
function mount(overrides: Partial<{ article: Article | null; canSend: boolean; showTrigger: boolean }> = {}) {
  const state = reactive({ article: article as Article | null, canSend: true, showTrigger: false, ...overrides })
  let instance!: Sender
  app = createApp({ setup() { return () => h(ManualYiyiSend, { ...state, ref: value => { instance = value as unknown as Sender } }) } })
  app.mount(host)
  return { instance, state }
}
function defaultApi(path: string) {
  if (path === '/manual-yiyi/capabilities') return capability
  if (path === '/articles/a/yiyi/tasks' || path === '/manual-yiyi/tasks') return { items: [] }
  if (path === '/articles/a/yiyi/previews') return preview
  if (path === '/manual-yiyi/previews/preview-a/confirm' || path === '/manual-yiyi/tasks/task-a') return task
  throw Error('Unexpected API ' + path)
}
async function openPreview() {
  const mounted = mount()
  await mounted.instance.show('immediate'); await flush()
  button('同步并核对发送内容').click(); await flush()
  return mounted
}
beforeEach(() => {
  host = document.createElement('div'); document.body.append(host)
  apiMock.mockReset(); apiMock.mockImplementation(async (path: string) => defaultApi(path))
  operationIdMock.mockReset(); operationIdMock.mockReturnValue('operation-fixed-key')
})
afterEach(() => { app?.unmount(); host.remove(); vi.useRealTimers(); vi.restoreAllMocks() })

it('uses only configured recipients and sends the exact preview and confirmation payloads', async () => {
  await openPreview()
  expect(apiMock).toHaveBeenCalledWith('/articles/a/yiyi/previews', { method: 'POST', body: JSON.stringify({ publishedRevision: 2, publicationVersion: 3, scope: 'configured' }), signal: expect.any(AbortSignal) })
  expect(host.querySelector('input')).toBeNull()
  expect(host.textContent).not.toContain('指定成员')
  expect(host.textContent).not.toContain('全部人员')
  expect(host.textContent).not.toContain('确认预约')
  expect(host.textContent).toContain('图片发送 2 条')
  expect(host.textContent).toContain('视频的正文和可点击普通网址合为 1 条文字')
  expect(host.textContent).toContain('包含视频网址')
  expect(host.textContent).toContain('不自动拆分')
  expect(host.textContent).toContain('1000 个 Unicode 码点')
  const confirm = button('确认立即发送')
  expect(confirm.disabled).toBe(false)
  confirm.click(); confirm.dispatchEvent(new MouseEvent('click')); await flush()
  const calls = apiMock.mock.calls.filter(([path]) => path.endsWith('/confirm'))
  expect(calls).toHaveLength(1)
  expect(JSON.parse(calls[0][1].body)).toEqual({ requestKey: 'operation-fixed-key', confirm: true })
  expect(calls[0][1].method).toBe('POST')
  expect(operationIdMock).toHaveBeenCalledTimes(1)
  expect(apiMock.mock.calls.every(([path]) => !path.includes('members') && !path.includes('/cancel') && !path.includes('/refresh'))).toBe(true)
})

it('shows unknown recipient counts without inventing zeros and allows confirmation', async () => {
  await openPreview()
  const review = host.querySelector('[aria-label="发送前核对"]')!
  expect(review.textContent).toContain('总人数：未知；可发送：未知；未绑定：未知')
  expect(review.textContent).not.toContain('0 人')
  expect(review.textContent).toContain('42 个 Unicode 码点')
  expect(button('确认立即发送').disabled).toBe(false)
})

it('does not compute or fabricate the optional text count', async () => {
  apiMock.mockImplementation(async (path: string) => path.endsWith('/previews') ? { ...preview, textCodePoints: undefined } : defaultApi(path))
  await openPreview()
  expect(host.querySelector('[aria-label="发送前核对"]')?.textContent).toContain('文本：未知')
})

it('blocks confirmation when the backend explicitly reports no eligible accounts', async () => {
  apiMock.mockImplementation(async (path: string) => path.endsWith('/previews') ? { ...preview, eligibleCount: 0 } : defaultApi(path))
  await openPreview()
  expect(button('确认立即发送').disabled).toBe(true)
  expect(operationIdMock).toHaveBeenCalledTimes(1)
  expect(apiMock.mock.calls.some(([path]) => path.endsWith('/confirm'))).toBe(false)
})

it.each([
  { available: true, reason: '' },
  { ...capability, recipientPolicy: 'selected' },
  { ...capability, recipientPolicy: 'all' },
  { ...capability, immediateOnly: false }
])('rejects incomplete or mismatched capability policy: %j', async value => {
  apiMock.mockImplementation(async (path: string) => path.endsWith('/capabilities') ? value : defaultApi(path))
  const { instance } = mount(); await instance.show('immediate'); await flush()
  expect(host.textContent).toContain('协议不一致，不能发送')
  expect(host.textContent).not.toContain('同步并核对发送内容')
  expect(apiMock.mock.calls.some(([path]) => path.endsWith('/previews'))).toBe(false)
})

it.each(['邑邑服务凭据尚未配置', ''])('explains an unavailable integration without credential inputs: %s', async reason => {
  apiMock.mockImplementation(async (path: string) => path.endsWith('/capabilities') ? { ...capability, available: false, reason } : defaultApi(path))
  const { instance } = mount(); await instance.show('immediate'); await flush()
  expect(host.textContent).toContain(reason || '邑邑发送接口尚未接入，不能发送')
  expect(host.querySelector('input')).toBeNull()
  expect(hasButton('确认立即发送')).toBe(false)
})

it('keeps the schedule entry compatible but never checks, queries or submits anything', async () => {
  const { instance } = mount({ showTrigger: true })
  expect([...host.querySelectorAll('button')].some(item => item.textContent === '预约发送')).toBe(false)
  await instance.show('schedule'); await flush()
  expect(host.textContent).toContain('当前协议不支持预约发送，不会核对或提交发送')
  expect(host.querySelector('input[type="datetime-local"]')).toBeNull()
  expect(host.textContent).not.toContain('同步并核对发送内容')
  expect(apiMock).not.toHaveBeenCalled()
})

it.each(['immediate', 'schedule', 'history'] as const)('does not open or query without send permission: %s', async mode => {
  const { instance } = mount({ canSend: false })
  await instance.show(mode); await flush()
  expect(apiMock).not.toHaveBeenCalled()
  expect(host.querySelector('[role="dialog"]')).toBeNull()
})

it('does not open a new send on a draft', async () => {
  const { instance } = mount({ article: { ...article, status: 'draft' } })
  await instance.show('immediate'); await flush()
  expect(apiMock).not.toHaveBeenCalled()
  expect(host.querySelector('[role="dialog"]')).toBeNull()
})

it('locks a timed-out attempt across local lookups and reopening without a new key or retry', async () => {
  vi.useFakeTimers()
  apiMock.mockImplementation((path: string, options?: RequestInit) => path.endsWith('/confirm') ? new Promise((_, reject) => options?.signal?.addEventListener('abort', () => reject(Error('timeout')))) : Promise.resolve(defaultApi(path)))
  const { instance } = await openPreview()
  button('确认立即发送').click(); await flush()
  await vi.advanceTimersByTimeAsync(35000); await flush()
  expect(host.textContent).toContain('本次提交已锁定')
  expect(host.textContent).not.toContain('同步并核对发送内容')
  expect(hasButton('确认立即发送')).toBe(false)
  button('查询本地记录').click(); await flush()
  button('关闭').click(); await flush()
  await instance.show('immediate'); await flush()
  expect(host.textContent).toContain('本次提交已锁定')
  expect(hasButton('确认立即发送')).toBe(false)
  expect(apiMock.mock.calls.filter(([path]) => path.endsWith('/confirm'))).toHaveLength(1)
  expect(operationIdMock).toHaveBeenCalledTimes(1)
  expect(apiMock.mock.calls.filter(([path]) => path.endsWith('/tasks')).every(([, options]) => !options?.method || options.method === 'GET')).toBe(true)
})

it('keeps unknown task receipts unknown and reads only the local task on refresh', async () => {
  await openPreview(); button('确认立即发送').click(); await flush()
  const outcome = host.querySelector('[aria-label="发送结果"]')!
  expect(outcome.textContent).toContain('目标账号：未知；完整成功：未知；失败：未知')
  expect(outcome.textContent).not.toContain('0 个')
  expect(outcome.textContent).toContain('不得自动重试或更换幂等键重发')
  expect(outcome.textContent).toContain('部分消息可能已经送达')
  apiMock.mockClear()
  button('查询本地记录').click(); await flush()
  expect(apiMock.mock.calls).toEqual([['/manual-yiyi/tasks/task-a'], ['/articles/a/yiyi/tasks']])
  expect(host.textContent).toContain('查询只读取结果，不会重新发送')
  expect(operationIdMock).toHaveBeenCalledTimes(1)
})

it.each([
  ['accepted', '上游报告所有账号的全部消息均完整发送成功，但不代表成员已读'],
  ['partial', '部分消息仍可能已经送达'],
  ['failed', '部分消息仍可能已经送达'],
  ['done', '上游 done 不代表全部账号成功']
])('explains receipt status conservatively: %s', async (status, explanation) => {
  apiMock.mockImplementation(async (path: string) => path.endsWith('/confirm') ? { ...task, status, notifyAccounts: ['account'], notifyOk: status === 'accepted' ? ['account'] : [], notifyFail: status === 'accepted' ? [] : ['account'], deliveryMayBePartial: status !== 'accepted' } : defaultApi(path))
  await openPreview(); button('确认立即发送').click(); await flush()
  expect(host.querySelector('[aria-label="发送结果"]')?.textContent).toContain(explanation)
  expect(host.textContent).not.toContain('渠道已受理')
})

it('shows old scheduled and cancelled tasks as history only without cancellation controls', async () => {
  const oldTasks = [{ ...task, status: 'scheduled', scheduledAt: '2027-01-01T09:00:00+08:00' }, { ...task, id: 'cancelled-task', status: 'cancelled' }]
  apiMock.mockImplementation(async (path: string) => path === '/manual-yiyi/tasks' ? { items: oldTasks } : defaultApi(path))
  const { instance } = mount({ article: { ...article, status: 'draft' } })
  await instance.show('history'); await flush()
  expect(host.textContent).toContain('包含已撤回文章')
  const records = host.querySelectorAll<HTMLButtonElement>('.yiyi-history button')
  records[0]!.click(); await flush()
  expect(host.textContent).toContain('历史预约记录')
  expect(host.textContent).toContain('仅展示历史记录')
  records[1]!.click(); await flush()
  expect(host.textContent).toContain('历史已取消记录')
  expect(hasButton('取消预约发送')).toBe(false)
  expect(host.textContent).not.toContain('同步并核对发送内容')
  expect(apiMock.mock.calls).toEqual([['/manual-yiyi/tasks']])
})

it('opens own local history without a readable article but refuses new sends', async () => {
  const { instance } = mount({ article: null })
  await instance.show('history'); await flush()
  expect(apiMock.mock.calls).toEqual([['/manual-yiyi/tasks']])
  apiMock.mockClear(); await instance.show('immediate')
  expect(apiMock).not.toHaveBeenCalled()
})

it('discards a late capability response after closing without starting history reads', async () => {
  const pending = deferred<typeof capability>()
  apiMock.mockReturnValue(pending.promise)
  const { instance } = mount()
  const opening = instance.show('immediate'); await flush()
  button('关闭').click(); await flush()
  pending.resolve(capability); await opening; await flush()
  expect(host.querySelector('[role="dialog"]')).toBeNull()
  expect(apiMock.mock.calls).toEqual([['/manual-yiyi/capabilities']])
})

it('does not apply a preview from a closed generation to a reopened dialog', async () => {
  const pending = deferred<typeof preview>()
  apiMock.mockImplementation((path: string) => path.endsWith('/previews') ? pending.promise : Promise.resolve(defaultApi(path)))
  const { instance } = mount(); await instance.show('immediate'); await flush()
  button('同步并核对发送内容').click(); await flush()
  button('关闭').click(); await flush()
  await instance.show('immediate'); await flush()
  pending.resolve(preview); await flush()
  expect(host.querySelector('[aria-label="发送前核对"]')).toBeNull()
  expect(button('确认立即发送').disabled).toBe(true)
  expect(operationIdMock).not.toHaveBeenCalled()
})

it('discards late history when send permission is revoked', async () => {
  const pending = deferred<{ items: typeof task[] }>()
  apiMock.mockReturnValue(pending.promise)
  const { instance, state } = mount()
  const opening = instance.show('history'); await flush()
  state.canSend = false; await flush()
  pending.resolve({ items: [task] }); await opening; await flush()
  expect(host.querySelector('[role="dialog"]')).toBeNull()
  expect(host.textContent).not.toContain('task-a')
  apiMock.mockClear(); await instance.show('history')
  expect(apiMock).not.toHaveBeenCalled()
})

it('does not reinterpret legacy acceptance without account arrays as complete delivery', async () => {
  apiMock.mockImplementation(async (path: string) => path === '/manual-yiyi/tasks' ? { items: [{ ...task, status: 'accepted', notifyOk: null, notifyFail: null }] } : defaultApi(path))
  const { instance } = mount()
  await instance.show('history'); await flush()
  const entry = host.querySelector<HTMLButtonElement>('.yiyi-history button')!
  expect(entry.textContent).toContain('历史渠道受理，逐账号结果待核查')
  entry.click(); await flush()
  expect(host.querySelector('[aria-label="发送结果"]')?.textContent).toContain('不能据此判定全部送达或已读')
  expect(host.querySelector('[aria-label="发送结果"]')?.textContent).not.toContain('上游报告全部完整成功')
})


it('keeps synchronization separate from confirmation and prevents duplicate previews while pending', async () => {
  const pending = deferred<typeof preview>()
  apiMock.mockImplementation((path: string) => path.endsWith('/previews') ? pending.promise : Promise.resolve(defaultApi(path)))
  const { instance } = mount(); await instance.show('immediate'); await flush()
  expect(host.textContent).toContain('同步核验不会自动通知')
  button('同步并核对发送内容').click(); await flush()
  expect(host.textContent).toContain('正在同步并核验发送内容')
  expect(button('同步并核对发送内容').disabled).toBe(true)
  expect(button('确认立即发送').disabled).toBe(true)
  button('关闭').click(); await flush()
  await instance.show('immediate'); await flush()
  expect(button('同步并核对发送内容').disabled).toBe(true)
  expect(apiMock.mock.calls.filter(([path]) => path.endsWith('/previews'))).toHaveLength(1)
  expect(apiMock.mock.calls.some(([path]) => path.endsWith('/confirm'))).toBe(false)
  pending.resolve(preview); await flush()
  expect(button('确认立即发送').disabled).toBe(true)
})

it('does not expose unexpected preview errors or allow confirmation', async () => {
  apiMock.mockImplementation(async (path: string) => {
    if (path.endsWith('/previews')) throw new Error('private upstream details')
    return defaultApi(path)
  })
  const { instance } = mount(); await instance.show('immediate'); await flush()
  button('同步并核对发送内容').click(); await flush()
  expect(host.textContent).toContain('同步核验结果未知')
  expect(host.textContent).not.toContain('private upstream details')
  expect(button('确认立即发送').disabled).toBe(true)
  expect(apiMock.mock.calls.some(([path]) => path.endsWith('/confirm'))).toBe(false)
})


it.each(['yiyi_sync_busy', 'yiyi_sync_unknown', 'yiyi_sync_mismatch'])('shows the sanitized server message and never confirms %s', async (errorKey) => {
  const failure = Object.assign(new ApiError('服务端脱敏提示', 409), { errorKey })
  apiMock.mockImplementation(async (path: string) => {
    if (path.endsWith('/previews')) throw failure
    return defaultApi(path)
  })
  const { instance } = mount(); await instance.show('immediate'); await flush()
  button('同步并核对发送内容').click(); await flush()
  expect(host.textContent).toContain('服务端脱敏提示')
  expect(button('确认立即发送').disabled).toBe(true)
  expect(apiMock.mock.calls.some(([path]) => path.endsWith('/confirm'))).toBe(false)
})

it('waits 180 seconds before aborting synchronization and never confirms on timeout', async () => {
  vi.useFakeTimers()
  let signal: AbortSignal | undefined
  apiMock.mockImplementation((path: string, options?: RequestInit) => {
    if (!path.endsWith('/previews')) return Promise.resolve(defaultApi(path))
    signal = options?.signal as AbortSignal
    return new Promise((_, reject) => signal!.addEventListener('abort', () => reject(new Error('network details'))))
  })
  const { instance } = mount(); await instance.show('immediate'); await flush()
  button('同步并核对发送内容').click(); await flush()
  await vi.advanceTimersByTimeAsync(179999)
  expect(signal?.aborted).toBe(false)
  await vi.advanceTimersByTimeAsync(1); await flush()
  expect(signal?.aborted).toBe(true)
  expect(host.textContent).toContain('同步核验超时，结果未知')
  expect(host.textContent).not.toContain('network details')
  expect(button('确认立即发送').disabled).toBe(true)
  expect(apiMock.mock.calls.some(([path]) => path.endsWith('/confirm'))).toBe(false)
})


it.each([
  ['image', '图片'],
])('shows the server notification and %s attachment without confirming automatically', async (attachmentType, label) => {
  const notificationText = '服务端整理文字\n（如图）\n（见视频）'
  apiMock.mockImplementation(async (path: string) => path.endsWith('/previews')
    ? { ...preview, notificationText, attachmentType, messageCount: 2 }
    : defaultApi(path))
  await openPreview()
  const text = host.querySelector('[aria-label="第1条文字预览"]')
  expect(text?.textContent).toBe(notificationText)
  expect(text?.classList.contains('yiyi-notification-text')).toBe(true)
  expect(host.textContent).toContain('第2条附件：' + label)
  expect(host.textContent).toContain('消息条数：2')
  expect(apiMock.mock.calls.some(([path]) => path.endsWith('/confirm'))).toBe(false)
})

it('confirms the server video link as one text message without sending a URL in either request', async () => {
  const notificationText = '服务端正文 <img src=x onerror=alert(1)>\n视频链接（点击观看）：\nhttps://example.com/video'
  apiMock.mockImplementation(async (path: string) => path.endsWith('/previews')
    ? { ...preview, notificationText, deliveryFormat: 'video_link', attachmentType: null, messageCount: 1 }
    : path.endsWith('/confirm') ? { ...task, deliveryFormat: 'video_link' } : defaultApi(path))
  await openPreview()
  const review = host.querySelector('[aria-label="发送前核对"]')!
  expect(review.querySelector('[aria-label="第1条文字预览"]')?.textContent).toBe(notificationText)
  expect(review.querySelector('img')).toBeNull()
  expect(review.textContent).toContain('视频网址（已包含在文字中，点击观看）')
  expect(review.textContent).not.toContain('无附件，仅发送文字')
  expect(review.textContent).toContain('消息条数：1')
  expect(button('确认立即发送').disabled).toBe(false)
  expect(apiMock.mock.calls.some(([path]) => path.endsWith('/confirm'))).toBe(false)
  button('确认立即发送').click(); await flush()
  expect(host.querySelector('[aria-label="发送结果"]')?.textContent).toContain('视频正文和网址合为 1 条文字')
  const requests = apiMock.mock.calls.filter(([path]) => path.endsWith('/previews') || path.endsWith('/confirm'))
  expect(requests.map(([, options]) => JSON.parse(options.body))).toEqual([
    { publishedRevision: 2, publicationVersion: 3, scope: 'configured' },
    { requestKey: 'operation-fixed-key', confirm: true },
  ])
})

it('blocks the legacy video card preview and requires synchronization again', async () => {
  apiMock.mockImplementation(async (path: string) => path.endsWith('/previews')
    ? { ...preview, attachmentType: 'video', messageCount: 2 }
    : defaultApi(path))
  await openPreview()
  expect(host.textContent).toContain('旧视频卡片（不可发送，请重新同步）')
  expect(host.textContent).toContain('请重新同步核对')
  expect(button('确认立即发送').disabled).toBe(true)
  expect(apiMock.mock.calls.some(([path]) => path.endsWith('/confirm'))).toBe(false)
})

it('shows no invented notification for legacy previews', async () => {
  apiMock.mockImplementation(async (path: string) => path.endsWith('/previews')
    ? { ...preview, notificationText: undefined, attachmentType: undefined, messageCount: undefined }
    : defaultApi(path))
  await openPreview()
  expect(host.textContent).toContain('暂无文字预览')
  expect(host.textContent).toContain('暂无附件预览')
  expect(host.querySelector('[aria-label="第1条文字预览"]')).toBeNull()
  expect(host.textContent).toContain('请重新同步核对')
  expect(button('确认立即发送').disabled).toBe(true)
  expect(apiMock.mock.calls.some(([path]) => path.endsWith('/confirm'))).toBe(false)
})

it('allows explicit confirmation of one text message without an attachment', async () => {
  apiMock.mockImplementation(async (path: string) => path.endsWith('/previews')
    ? { ...preview, notificationText: '服务端纯文字', attachmentType: null, messageCount: 1 }
    : defaultApi(path))
  await openPreview()
  expect(host.textContent).toContain('无附件，仅发送文字')
  expect(host.textContent).toContain('消息条数：1')
  expect(button('确认立即发送').disabled).toBe(false)
  expect(apiMock.mock.calls.some(([path]) => path.endsWith('/confirm'))).toBe(false)
  button('确认立即发送').click(); await flush()
  expect(apiMock.mock.calls.filter(([path]) => path.endsWith('/confirm'))).toHaveLength(1)
})


it.each([
  ['unknown delivery format', { deliveryFormat: 'unknown' }],
  ['video link with image', { deliveryFormat: 'video_link', attachmentType: 'image', messageCount: 2 }],
  ['video link with two messages', { deliveryFormat: 'video_link', attachmentType: null, messageCount: 2 }],
  ['missing message count', { messageCount: undefined }],
  ['three messages', { messageCount: 3 }],
  ['one message with an image', { messageCount: 1 }],
  ['two messages without an attachment', { attachmentType: null, messageCount: 2 }],
  ['unknown count without an attachment', { attachmentType: null, messageCount: null }],
  ['missing attachment type', { attachmentType: undefined }],
  ['invalid attachment type', { attachmentType: 'other' }],
  ['missing notification text', { notificationText: undefined }],
  ['empty notification text', { notificationText: '' }],
  ['blank notification text', { notificationText: '  \n ' }],
])('blocks confirmation for %s and asks for another synchronization', async (_description, changes) => {
  apiMock.mockImplementation(async (path: string) => path.endsWith('/previews') ? { ...preview, ...changes } : defaultApi(path))
  await openPreview()
  expect(host.textContent).toContain('请重新同步核对')
  expect(button('确认立即发送').disabled).toBe(true)
  expect(apiMock.mock.calls.some(([path]) => path.endsWith('/confirm'))).toBe(false)
})


it('unlocks a rejected outdated preview and requires a new synchronization', async () => {
  const failure = Object.assign(new ApiError('发送格式已变化，请重新核对', 409), { status: 409, errorKey: 'yiyi_preview_format_changed' })
  apiMock.mockImplementation(async (path: string) => {
    if (path.endsWith('/confirm')) throw failure
    return defaultApi(path)
  })
  await openPreview()
  button('确认立即发送').click(); await flush()
  expect(host.textContent).toContain('发送格式已变化，请重新核对')
  expect(host.textContent).not.toContain('本次提交已锁定')
  expect(host.querySelector('[aria-label="发送前核对"]')).toBeNull()
  expect(button('确认立即发送').disabled).toBe(true)
  expect(button('同步并核对发送内容').disabled).toBe(false)
  button('同步并核对发送内容').click(); await flush()
  expect(button('确认立即发送').disabled).toBe(false)
  expect(apiMock.mock.calls.filter(([path]) => path.endsWith('/previews'))).toHaveLength(2)
  expect(apiMock.mock.calls.filter(([path]) => path.endsWith('/confirm'))).toHaveLength(1)
})

const diagnostic = { source: 'query', stage: 'lookup', code: 'QUERY_FAILED', message: '查询失败', httpStatus: 502, businessCode: 0, upstreamCode: 'UP-1', upstreamMessage: '<img src=x onerror=alert(1)>', upstreamRequestId: 'ref-1' }

it('queries the upstream task via POST and renders diagnostics as text', async () => {
  const current = { ...task, upstreamQueryAvailable: true }
  const updated = { ...current, diagnostics: [diagnostic], lastQueriedAt: '2026-12-03T00:00:00Z', upstreamStatus: 'done' }
  apiMock.mockImplementation(async (path: string) => path.endsWith('/confirm') ? current : path.endsWith('/refresh') ? updated : defaultApi(path))
  await openPreview(); button('确认立即发送').click(); await flush()
  apiMock.mockClear(); button('查询上游结果').click(); await flush()
  expect(apiMock.mock.calls).toEqual([['/manual-yiyi/tasks/task-a/refresh', { method: 'POST', body: '{}' }], ['/articles/a/yiyi/tasks']])
  const outcome = host.querySelector('[aria-label="发送结果"]')!
  for (const text of ['QUERY_FAILED', 'lookup', '502', '业务码：0', 'UP-1', diagnostic.upstreamMessage, 'ref-1', '最近查询时间', '上游状态：done']) expect(outcome.textContent).toContain(text)
  expect(outcome.querySelector('img')).toBeNull()
  expect(apiMock.mock.calls.every(([path]) => !path.endsWith('/send') && !path.endsWith('/confirm'))).toBe(true)
})

it('keeps the existing task and displays a query error diagnostic', async () => {
  const current = { ...task, upstreamQueryAvailable: true }
  const failure = Object.assign(new ApiError('查询失败', 502), { status: 502, errorKey: 'query_error', diagnostic })
  apiMock.mockImplementation(async (path: string) => {
    if (path.endsWith('/confirm')) return current
    if (path.endsWith('/refresh')) throw failure
    return defaultApi(path)
  })
  await openPreview(); button('确认立即发送').click(); await flush()
  button('查询上游结果').click(); await flush()
  expect(host.querySelector('[aria-label="发送结果"]')?.textContent).toContain('本地任务：task-a')
  expect(host.textContent).toContain('错误码：query_error')
  expect(host.textContent).toContain('QUERY_FAILED')
  expect(host.textContent).toContain(diagnostic.upstreamMessage)
  expect(host.querySelector('img')).toBeNull()
  expect(hasButton('确认立即发送')).toBe(false)
})
