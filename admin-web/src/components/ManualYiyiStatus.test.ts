// @vitest-environment jsdom
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { createApp, h, nextTick, reactive } from 'vue'
const { apiMock } = vi.hoisted(() => ({ apiMock: vi.fn() }))
vi.mock('../api', () => ({ api: apiMock }))
vi.mock('element-plus', async () => {
  const { defineComponent, h } = await import('vue')
  return {
    ElTooltip: defineComponent({ setup(_, { slots, attrs }) { return () => h('span', attrs, slots.default?.()) } }),
    ElAlert: defineComponent({ props: ['title', 'description'], setup(props) { return () => h('p', [props.title, props.description]) } }),
    ElButton: defineComponent({ props: ['disabled', 'loading'], emits: ['click'], setup(props, { slots, emit }) { return () => h('button', { disabled: props.disabled || props.loading, onClick: () => emit('click') }, slots.default?.()) } })
  }
})
import ManualYiyiStatus from './ManualYiyiStatus.vue'
let app: ReturnType<typeof createApp>, host: HTMLDivElement
const capability = { available: true, reason: '', recipientPolicy: 'configured', immediateOnly: true }
async function flush() { for (let i = 0; i < 8; i++) await Promise.resolve(); await nextTick() }
async function mount(permissions = ['fire.content.send']) {
  const state = reactive({ permissions })
  app = createApp({ setup() { return () => h(ManualYiyiStatus, state) } })
  app.mount(host); await flush()
  return state
}
beforeEach(() => { host = document.createElement('div'); document.body.append(host); apiMock.mockReset() })
afterEach(() => { app?.unmount(); host.remove(); vi.restoreAllMocks() })

it('shows the specific missing integration reason without claiming usable sending', async () => {
  apiMock.mockResolvedValue({ ...capability, available: false, reason: '邑邑发送凭据尚未配置' })
  await mount()
  expect(apiMock.mock.calls).toEqual([['/manual-yiyi/capabilities']])
  expect(host.textContent).toContain('邑邑发送凭据尚未配置')
  expect(host.textContent).not.toContain('邑邑通知可用，发送前')
  expect(host.querySelector('input')).toBeNull()
})

it('explains unavailable capability even when the backend reason is empty', async () => {
  apiMock.mockResolvedValue({ ...capability, available: false })
  await mount()
  expect(host.textContent).toContain('邑邑发送接口尚未接入，不能发送')
})

it('distinguishes inspect permission from send permission', async () => {
  apiMock.mockResolvedValue(capability)
  await mount(['fire.content.edit'])
  expect(host.textContent).toContain('没有邑邑发送权限；不能发起发送')
  expect(host.textContent).not.toContain('不能选择成员')
  expect(host.textContent).not.toContain('邑邑通知可用，发送前')
})

it('describes fixed recipients and confirmation-only immediate sends, not delivery or read receipts', async () => {
  apiMock.mockResolvedValue(capability); await mount()
  expect(host.textContent).toContain('邑邑通知可用，发送前仍须核对并人工确认立即发送')
  expect(host.textContent).toContain('接收人由上游后端固定配置')
  expect(host.textContent).toContain('不支持选择接收人或预约发送')
  expect(host.textContent).toContain('不代表消息已送达或已读')
  expect(host.textContent).toContain('一条标题及全部正文文本 ＋ 一个附件（图片或视频二选一）')
  expect(host.textContent).toContain('不另发文章卡片')
  expect(host.textContent).toContain('无附件时仅发送文本')
  expect(host.textContent).toContain('不自动拆分')
  expect(host.textContent).toContain('1000 个 Unicode 码点')
  expect(host.querySelector('input')).toBeNull()
  expect(apiMock.mock.calls).toEqual([['/manual-yiyi/capabilities']])
})

it.each([
  { available: true, reason: '' },
  { ...capability, recipientPolicy: 'selected' },
  { ...capability, immediateOnly: false }
])('rejects an incomplete or mismatched capability policy: %j', async value => {
  apiMock.mockResolvedValue(value); await mount()
  expect(host.textContent).toContain('协议不一致，不能发送')
  expect(host.textContent).not.toContain('邑邑通知可用，发送前')
})

it('does not label a failed capability lookup as connected', async () => {
  apiMock.mockRejectedValue(Error('状态服务不可用')); await mount()
  expect(host.textContent).toContain('不能判定已接入')
  expect(host.textContent).toContain('状态服务不可用')
  expect(host.textContent).not.toContain('邑邑通知可用，发送前')
})

it('does not query capability without inspection permission', async () => {
  await mount(['fire.read'])
  expect(apiMock).not.toHaveBeenCalled()
  expect(host.textContent).toContain('无权查看邑邑通知能力')
  expect(host.querySelector('button')).toBeNull()
})

it('can manually recheck capability without any member or credential request', async () => {
  apiMock.mockResolvedValueOnce({ ...capability, available: false, reason: '尚未接入' }).mockResolvedValue(capability)
  await mount()
  host.querySelector<HTMLButtonElement>('button')!.click(); await flush()
  expect(apiMock.mock.calls).toEqual([['/manual-yiyi/capabilities'], ['/manual-yiyi/capabilities']])
  expect(host.textContent).toContain('邑邑通知可用，发送前')
})

it('ignores a pending capability response when permissions are revoked', async () => {
  let resolve!: (value: typeof capability) => void
  apiMock.mockReturnValue(new Promise(done => { resolve = done }))
  const state = await mount()
  state.permissions = ['fire.read']; await flush()
  resolve(capability); await flush()
  expect(host.textContent).toContain('无权查看邑邑通知能力')
  expect(host.textContent).not.toContain('邑邑通知可用，发送前')
  expect(apiMock).toHaveBeenCalledTimes(1)
})
