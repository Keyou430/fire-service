// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { createApp, nextTick } from 'vue'
const { apiMock } = vi.hoisted(() => ({ apiMock: vi.fn() }))
vi.mock('../../api', () => ({ api: apiMock }))
vi.mock('element-plus', async () => {
  const { defineComponent, h } = await import('vue')
  return {
    ElButton: defineComponent({ props: ['disabled','loading','nativeType'], emits:['click'], setup(props,{slots,emit}) { return () => h('button',{type:props.nativeType || 'button',disabled:props.disabled || props.loading,onClick:()=>emit('click')},slots.default?.()) } }),
    ElAlert: defineComponent({props:['title'],setup(props){return()=>h('div',{role:'alert'},props.title)}})
  }
})
import AuditLog from './AuditLog.vue'
let app: ReturnType<typeof createApp>, host: HTMLDivElement
const row = {id:'a'.repeat(32),actor:'LAN_TEST_A',action:'article.publish',target:'article-id',createdAt:'2026-12-02T03:00:00Z'}
const flush = async () => { for (let i=0;i<8;i++) await Promise.resolve(); await nextTick() }
async function mount() { host=document.createElement('div'); document.body.append(host); app=createApp(AuditLog); app.mount(host); await flush() }
function input(label: string,value: string){const element=host.querySelector('[aria-label="'+label+'"]') as HTMLInputElement; element.value=value;element.dispatchEvent(new Event(element.tagName==='SELECT'?'change':'input',{bubbles:true}))}
function submit(){host.querySelector('form')!.dispatchEvent(new Event('submit',{bubbles:true,cancelable:true}))}
beforeEach(()=>{apiMock.mockReset();apiMock.mockResolvedValue({items:[row],hasMore:false,nextCursor:null})})
afterEach(()=>{app?.unmount();host?.remove()})
describe('read-only operation audit',()=>{
  it('shows operation actor target and Shanghai time, with no mutation controls',async()=>{await mount();expect(host.textContent).toContain('立即发布');expect(host.textContent).toContain('LAN_TEST_A');expect(host.textContent).toContain('article-id');expect(host.textContent).toContain('11:00');expect(host.textContent).not.toContain('删除日志');expect(apiMock.mock.calls[0][0]).toBe('/audit-logs?pageSize=50')})
  it.each([['floor.upload', '上传图纸'], ['floor.activate', '切换当前图']])('shows and filters floor operation %s', async (action, label) => {
    apiMock.mockResolvedValue({ items: [{ ...row, action, target: 'floor-version-id' }], hasMore: false, nextCursor: null })
    await mount()
    expect(host.querySelector('tbody')?.textContent).toContain(label)
    expect(host.querySelector('option[value="' + action + '"]')?.textContent).toBe(label)
    input('日志操作类型', action)
    input('日志操作人', 'LAN_TEST_A')
    input('日志对象ID', 'floor-version-id')
    submit()
    await flush()
    const params = new URLSearchParams(apiMock.mock.lastCall![0].split('?')[1])
    expect(params.get('action')).toBe(action)
    expect(params.get('actor')).toBe('LAN_TEST_A')
    expect(params.get('target')).toBe('floor-version-id')
  })
  it('encodes filters and interprets datetime as Shanghai time',async()=>{await mount();input('日志操作人','actor&other');input('日志开始时间','2026-12-02T10:00');submit();await flush();const params=new URLSearchParams(apiMock.mock.lastCall![0].split('?')[1]);expect(params.get('actor')).toBe('actor&other');expect(params.get('since')).toBe('2026-12-02T02:00:00.000Z')})
  it('keeps the applied filter snapshot when loading another page',async()=>{apiMock.mockResolvedValueOnce({items:[row],hasMore:true,nextCursor:'a'.repeat(32)}).mockResolvedValueOnce({items:[{...row,id:'b'.repeat(32)}],hasMore:false,nextCursor:null});await mount();input('日志操作人','not-applied');([...host.querySelectorAll('button')].find(b=>b.textContent==='加载更早记录')!).click();await flush();const params=new URLSearchParams(apiMock.mock.lastCall![0].split('?')[1]);expect(params.get('cursor')).toBe('a'.repeat(32));expect(params.has('actor')).toBe(false);expect(host.querySelectorAll('tbody tr')).toHaveLength(2)})
  it('does not request an inverted time interval',async()=>{await mount();input('日志开始时间','2026-12-03T10:00');input('日志结束时间','2026-12-02T10:00');submit();await flush();expect(apiMock).toHaveBeenCalledTimes(1);expect(host.textContent).toContain('开始时间不能晚于结束时间')})
  it('shows query failure and its request reference without claiming empty success',async()=>{apiMock.mockRejectedValue(new Error('服务不可用（请求编号：'+ 'f'.repeat(32)+'）'));await mount();expect(host.querySelector('[role="alert"]')?.textContent).toContain('f'.repeat(32));expect(host.textContent).not.toContain('当前条件下暂无操作记录')})
  it('shows the empty state only after a successful query',async()=>{apiMock.mockResolvedValue({items:[],hasMore:false,nextCursor:null});await mount();expect(host.textContent).toContain('当前条件下暂无操作记录')})
})
