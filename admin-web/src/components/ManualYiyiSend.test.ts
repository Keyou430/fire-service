// @vitest-environment jsdom
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { createApp, nextTick } from 'vue'
const { apiMock } = vi.hoisted(() => ({ apiMock: vi.fn() }))
vi.mock('../api', () => ({ api: apiMock, json: (method: string, body: unknown) => ({ method, body: JSON.stringify(body) }) }))
vi.mock('element-plus', async () => {
  const { defineComponent, h } = await import('vue')
  return {
    ElTooltip: defineComponent({ setup(_, { slots, attrs }) { return () => h('span', attrs, slots.default?.()) } }),
    ElButton: defineComponent({ props: ['disabled','loading'], emits: ['click'], setup(props,{slots,emit}) { return () => h('button',{ disabled: props.disabled || props.loading, onClick: () => emit('click') },slots.default?.()) } }),
    ElDialog: defineComponent({ props: ['modelValue','title'], setup(props,{slots}) { return () => props.modelValue ? h('section',{role:'dialog','aria-label':props.title},[slots.default?.(),slots.footer?.()]) : null } }),
    ElAlert: defineComponent({ props: ['title'], setup(props) { return () => h('p',props.title) } }),
    ElEmpty: defineComponent({ props: ['description'], setup(props) { return () => h('p',props.description) } })
  }
})
import ManualYiyiSend from './ManualYiyiSend.vue'
import type { Article } from '../api'
let app: ReturnType<typeof createApp>, host: HTMLDivElement
const article = { id:'a',title:'已撤回的文章',kind:'news',content:'<p>正文</p>',summary:'',revision:1,publishedRevision:1,publicationVersion:3,status:'draft',publishedAt:null,publicationBatch:'batch',scheduledAt:null,publicationReason:'' } as Article
const task = { id:'task-a',articleId:'a',title:article.title,publishedRevision:1,publicationVersion:2,scopeLabel:'指定成员',totalCount:1,eligibleCount:1,unboundCount:0,status:'scheduled',scheduledAt:'2027-01-01T09:00:00+08:00',startedAt:null,acceptedCount:0,failedCount:0,unknownCount:0,reason:'',createdAt:'2026-11-27T00:00:00Z' }
async function flush() { for(let i=0;i<8;i++) await Promise.resolve(); await nextTick() }
function button(text: string) { const result=[...host.querySelectorAll('button')].find(value=>value.textContent?.trim()===text); if(!result)throw Error('Missing button '+text); return result }
beforeEach(()=>{host=document.createElement('div');document.body.append(host);apiMock.mockReset()})
afterEach(()=>{app?.unmount();host.remove();vi.restoreAllMocks()})
it('loads, inspects and cancels old tasks on a withdrawn article without querying members or creating a send', async()=>{
  let status='scheduled'
  apiMock.mockImplementation(async(path: string)=>{
    if(path==='/manual-yiyi/tasks')return {items:[{...task,status}]}
    if(path==='/manual-yiyi/tasks/task-a/cancel'){status='cancelled';return {...task,status}}
    throw Error('Unexpected API '+path)
  })
  app=createApp(ManualYiyiSend,{article,canSend:true,showTrigger:false})
  const instance=app.mount(host) as unknown as {show:(mode:string)=>Promise<void>}
  await instance.show('history');await flush()
  expect(host.querySelector('[aria-label="发送记录"]')).not.toBeNull()
  expect(host.textContent).not.toContain('核对接收范围')
  const historyButton=host.querySelector('.yiyi-history button') as HTMLButtonElement
  historyButton.click();await flush();button('取消预约发送').click();await flush()
  expect(apiMock).toHaveBeenCalledWith('/manual-yiyi/tasks/task-a/cancel',expect.objectContaining({method:'POST'}))
  expect(host.textContent).toContain('预约已取消')
  expect(apiMock.mock.calls.every(([path])=>path==='/manual-yiyi/tasks'||path.endsWith('/cancel'))).toBe(true)
})
it('never opens a new send on a draft even if invoked directly',async()=>{
  app=createApp(ManualYiyiSend,{article,canSend:true,showTrigger:false})
  const instance=app.mount(host) as unknown as {show:(mode:string)=>Promise<void>}
  await instance.show('immediate');await flush()
  expect(apiMock).not.toHaveBeenCalled();expect(host.querySelector('[role="dialog"]')).toBeNull()
})
it('does not expose another role task history without send permission',async()=>{
  app=createApp(ManualYiyiSend,{article,canSend:false,showTrigger:false})
  const instance=app.mount(host) as unknown as {show:(mode:string)=>Promise<void>}
  await instance.show('history');expect(apiMock).not.toHaveBeenCalled()
})

it('opens own history without any readable article and still refuses new sends',async()=>{
  apiMock.mockResolvedValue({items:[task]})
  app=createApp(ManualYiyiSend,{article:null,canSend:true,showTrigger:false})
  const instance=app.mount(host) as unknown as {show:(mode:string)=>Promise<void>}
  await instance.show('history');await flush()
  expect(apiMock).toHaveBeenCalledWith('/manual-yiyi/tasks')
  expect(host.textContent).toContain('包含已撤回文章')
  expect(host.textContent).not.toContain('核对接收范围')
  apiMock.mockClear();await instance.show('immediate')
  expect(apiMock).not.toHaveBeenCalled()
})
