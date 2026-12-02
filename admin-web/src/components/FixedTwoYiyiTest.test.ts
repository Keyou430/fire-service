// @vitest-environment jsdom
import { createApp, nextTick } from 'vue'
import { beforeEach, afterEach, it, expect, vi } from 'vitest'
const { apiMock, confirmMock } = vi.hoisted(() => ({ apiMock: vi.fn(), confirmMock: vi.fn() }))
vi.mock('../api', () => ({ api: apiMock, json: (method: string, data: unknown) => ({method, body: JSON.stringify(data)}) }))
vi.mock('element-plus', async () => {
  const {defineComponent, h} = await import('vue')
  return {
    ElTooltip: defineComponent({ setup(_, { slots, attrs }) { return () => h('span', attrs, slots.default?.()) } }),
    ElButton: defineComponent({props:['disabled','loading'],emits:['click'],setup(p,{slots,emit}) {return()=>h('button',{disabled:p.disabled||p.loading,onClick:()=>emit('click')},slots.default?.())}}),
    ElDialog: defineComponent({props:['modelValue','title'],setup(p,{slots}) {return()=>p.modelValue?h('section',{role:'dialog','aria-label':p.title},[slots.default?.(),slots.footer?.()]):null}}),
    ElAlert: defineComponent({props:['title'],setup(p){return()=>h('p',p.title)}}),
    ElMessage:{info:vi.fn()}, ElMessageBox:{confirm:confirmMock}
  }
})
import FixedTwoYiyiTest from './FixedTwoYiyiTest.vue'
import type { Article } from '../api'
const article={id:'local-a',title:'本机测试文章',revision:1,publicationVersion:2,publishedRevision:1,status:'published'} as Article
const receipt={articleId:'local-a',title:article.title,publicationVersion:2,status:'reported',accounts:['test-member-a','test-member-b'],notifyOk:['test-member-a','test-member-b'],notifyFail:[],upstreamTaskId:'task-test',upstreamContentId:'cnt-test',reason:'仅为接口报告，不代表已读'}
let app:ReturnType<typeof createApp>, host:HTMLDivElement
async function flush(){for(let i=0;i<10;i++)await Promise.resolve();await nextTick()}
function button(name:string){const value=[...host.querySelectorAll('button')].find(b=>b.textContent?.trim()===name);if(!value)throw Error('Missing '+name);return value}
function mount(value:Article|null=article,eligible=true){app=createApp(FixedTwoYiyiTest,{article:value,eligible});return app.mount(host) as unknown as {show:(mode:'send'|'schedule'|'history')=>Promise<void>}}
beforeEach(()=>{host=document.createElement('div');document.body.append(host);apiMock.mockReset();confirmMock.mockReset();confirmMock.mockResolvedValue(true);apiMock.mockResolvedValue({items:[]})})
afterEach(()=>{app?.unmount();host.remove();vi.useRealTimers()})
it('shows the exact fixed accounts without sending when opened',async()=>{await mount().show('send');expect(host.textContent).toContain('test-member-a、test-member-b');expect(apiMock.mock.calls.every(([,o])=>!o?.method)).toBe(true)})
it('requires a click, sends the current revision and never resubmits a returned result',async()=>{apiMock.mockImplementation(async(path:string)=>path.endsWith('/send')?receipt:{items:[]});await mount().show('send');button('确认向两个测试账号发送').click();await flush();const posts=apiMock.mock.calls.filter(([,o])=>o?.method==='POST');expect(posts).toHaveLength(1);expect(JSON.parse(posts[0][1].body)).toMatchObject({revision:1,publicationVersion:2,confirm:true});expect(button('确认向两个测试账号发送').disabled).toBe(true);expect(host.textContent).toContain('上游报告成功 2')})
it('does not open a new send when saving or publishing is still required',async()=>{await mount(article,false).show('send');expect(apiMock).not.toHaveBeenCalled();expect(host.querySelector('[role=dialog]')).toBeNull()})
it('allows read-only test history without a selected article and never sends',async()=>{apiMock.mockResolvedValue({items:[receipt]});await mount(null,false).show('history');expect(host.textContent).toContain(article.title);expect(host.textContent).not.toContain('确认向两个测试账号发送');expect(apiMock.mock.calls.every(([p,o])=>p==='/local-test-yiyi/records'&&!o?.method)).toBe(true)})

it('explains an existing attempt and preserves duplicate-send protection',async()=>{apiMock.mockResolvedValue({items:[receipt]});await mount().show('send');const confirm=button('确认向两个测试账号发送');expect(confirm.disabled).toBe(true);expect(confirm.closest('[data-disabled-reason]')?.getAttribute('data-disabled-reason')).toContain('不能重复发送');confirm.click();await flush();expect(apiMock.mock.calls.every(([,o])=>!o?.method)).toBe(true)})

it('validates the minute-level scheduled time before making any send request',async()=>{await mount().show('schedule');button('确认预约向两个测试账号发送').click();await flush();expect(host.textContent).toContain('请选择完整的北京时间');expect(apiMock.mock.calls.every(([,o])=>!o?.method)).toBe(true)})
it('confirms the fixed-two schedule explicitly and polls only its original result',async()=>{
  vi.useFakeTimers()
  const planned=new Date((Math.floor(Date.now()/60000)+5)*60000+8*3600000).toISOString().slice(0,16)
  const pending={...receipt,status:'scheduled',schedulerOwner:'independent',sendMode:'schedule',scheduledAt:planned+':00+08:00',notifyOk:[],notifyFail:[]}
  let sent=false,queries=0
  apiMock.mockImplementation(async(path:string,options?:RequestInit)=>{if(options?.method==='POST'){sent=true;return pending}if(sent&&++queries>1)return{items:[{...receipt,sendMode:'schedule',scheduledAt:pending.scheduledAt}]};return{items:sent?[pending]:[]}})
  await mount().show('schedule')
  const input=host.querySelector('[aria-label="固定两账号预约发送时间（北京时间）"]') as HTMLInputElement
  input.value=planned;input.dispatchEvent(new Event('input',{bubbles:true}));await flush()
  button('确认预约向两个测试账号发送').click();await flush()
  const posts=apiMock.mock.calls.filter(([,o])=>o?.method==='POST')
  expect(posts).toHaveLength(1);expect(JSON.parse(posts[0][1].body)).toMatchObject({confirm:true,sendMode:'schedule',scheduledAt:pending.scheduledAt})
  expect(button('确认预约向两个测试账号发送').disabled).toBe(true)
  await vi.advanceTimersByTimeAsync(5000);await flush()
  expect(host.textContent).toContain('reported');expect(apiMock.mock.calls.filter(([,o])=>o?.method==='POST')).toHaveLength(1)
})


it('explains independent scheduling and cancels only after a second confirmation',async()=>{
  const pending={...receipt,status:'scheduled',schedulerOwner:'independent',sendMode:'schedule',upstreamTaskId:null,scheduledAt:'2030-01-01T10:00:00+08:00',notifyOk:[],notifyFail:[]}
  let cancelled=false
  apiMock.mockImplementation(async(path:string,options?:RequestInit)=>{if(options?.method==='POST'){cancelled=true;return{...pending,status:'cancelled',reason:'原预约已取消'}}return{items:[{...pending,status:cancelled?'cancelled':'scheduled'}]}})
  await mount().show('schedule')
  expect(host.textContent).toContain('调度归属：独立后端')
  expect(host.textContent).toContain('上游未创建任务')
  button('取消原预约').click();await flush()
  expect(confirmMock).toHaveBeenCalledOnce()
  const posts=apiMock.mock.calls.filter(([,o])=>o?.method==='POST')
  expect(posts).toHaveLength(1);expect(posts[0][0]).toBe('/local-test-yiyi/articles/local-a/cancel')
  expect(JSON.parse(posts[0][1].body)).toEqual({publicationVersion:2,upstreamTaskId:null,confirm:true})
  expect(host.textContent).toContain('cancelled')
})
it('does not cancel or send when the cancel confirmation is dismissed',async()=>{
  const pending={...receipt,status:'scheduled',schedulerOwner:'independent',sendMode:'schedule',notifyOk:[],notifyFail:[]}
  apiMock.mockResolvedValue({items:[pending]});confirmMock.mockRejectedValue('cancel')
  await mount().show('history');button('取消原预约').click();await flush()
  expect(apiMock.mock.calls.every(([,o])=>!o?.method)).toBe(true)
})
it('identifies legacy appointments and never offers cancellation of a claimed local attempt',async()=>{
  const legacy={...receipt,status:'scheduled',sendMode:'schedule'}
  const claimed={...receipt,articleId:'second',status:'unknown',schedulerOwner:'independent',sendMode:'schedule'}
  apiMock.mockResolvedValue({items:[legacy,claimed]});await mount().show('history')
  expect(host.textContent).toContain('旧上游预约（不自动接管）')
  expect([...host.querySelectorAll('button')].filter(b=>b.textContent?.trim()==='取消原预约')).toHaveLength(1)
})
