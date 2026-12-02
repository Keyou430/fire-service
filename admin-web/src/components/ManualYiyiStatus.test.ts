// @vitest-environment jsdom
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { createApp, nextTick } from 'vue'
const { apiMock } = vi.hoisted(()=>({apiMock:vi.fn()}))
vi.mock('../api',()=>({api:apiMock}))
vi.mock('element-plus',async()=>{const {defineComponent,h}=await import('vue');return {
 ElTooltip:defineComponent({setup(_,{slots,attrs}){return()=>h('span',attrs,slots.default?.())}}),
 ElAlert:defineComponent({props:['title','description'],setup(props){return()=>h('p',[props.title,props.description])}}),
 ElButton:defineComponent({setup(_,{slots}){return()=>h('button',slots.default?.())}})
}})
import ManualYiyiStatus from './ManualYiyiStatus.vue'
let app:ReturnType<typeof createApp>,host:HTMLDivElement
async function mount(permissions=['fire.content.send']){app=createApp(ManualYiyiStatus,{permissions});app.mount(host);for(let i=0;i<8;i++)await Promise.resolve();await nextTick()}
beforeEach(()=>{host=document.createElement('div');document.body.append(host);apiMock.mockReset()})
afterEach(()=>{app?.unmount();host.remove()})
it('reports the independent missing-provider reason without claiming delivery',async()=>{apiMock.mockResolvedValue({available:false,reason:'成员目录和发送接口未接通'});await mount();expect(apiMock).toHaveBeenCalledWith('/manual-yiyi/capabilities');expect(host.textContent).toContain('成员目录和发送接口未接通');expect(host.textContent).not.toContain('成员通知可用，发送前')})
it('distinguishes lack of permission from usable sending capability',async()=>{apiMock.mockResolvedValue({available:false,reason:'当前账号未获数管映射的邑邑发送权限'});await mount(['fire.content.edit']);expect(host.textContent).toContain('没有邑邑发送权限');expect(host.textContent).not.toContain('成员通知可用，发送前')})
it('marks available as a confirmation capability, not delivered',async()=>{apiMock.mockResolvedValue({available:true,reason:''});await mount();expect(host.textContent).toContain('成员通知可用，发送前仍须核对并确认');expect(host.textContent).toContain('不代表消息已送达')})
it('does not label a failed status lookup as connected',async()=>{apiMock.mockRejectedValue(Error('状态服务不可用'));await mount();expect(host.textContent).toContain('不能判定已接入');expect(host.textContent).not.toContain('成员通知可用，发送前')})
it('does not query an unauthorized capability endpoint',async()=>{await mount(['fire.read']);expect(apiMock).not.toHaveBeenCalled();expect(host.textContent).toContain('无权查看成员通知能力')})
