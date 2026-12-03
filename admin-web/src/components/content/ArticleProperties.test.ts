// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { createApp, h, nextTick, reactive, ref } from 'vue'
import ArticleProperties from './ArticleProperties.vue'
let app: ReturnType<typeof createApp>, host: HTMLDivElement
const model = reactive({ title: '未保存的标题', summary: '未保存的摘要', content: '<p>正文</p>', kind: 'news' as 'news' | 'notice' })
const properties = ref<InstanceType<typeof ArticleProperties>>()
async function mount() { host=document.createElement('div'); document.body.append(host); app=createApp({ setup:()=>()=>h(ArticleProperties,{ ref:properties, modelValue:model, editable:true, chosen:true, saveAttempted:false, 'onUpdate:modelValue':value=>Object.assign(model,value) }) }); app.mount(host); await nextTick() }
function heading(name: string) { return [...host.querySelectorAll<HTMLButtonElement>('.property-section-heading button')].find(value=>value.textContent?.includes(name))! }
beforeEach(()=>{ vi.stubGlobal('ResizeObserver',class { observe() {} unobserve() {} disconnect() {} }) })
afterEach(()=>{ app?.unmount(); host?.remove(); vi.unstubAllGlobals() })
describe('existing property sidebar accordion',()=>{
  it('links headings and panels, and makes collapsed fields inert without unmounting them',async()=>{ await mount(); const title=host.querySelector('[aria-label="文章标题"]'), summary=host.querySelector('[aria-label="文章摘要"]'); expect(heading('基本信息').getAttribute('aria-expanded')).toBe('true'); expect(heading('摘要说明').getAttribute('aria-expanded')).toBe('false'); heading('摘要说明').click(); await nextTick(); expect(host.querySelector('[aria-label="文章标题"]')).toBe(title); expect(host.querySelector('[aria-label="文章摘要"]')).toBe(summary); const main=document.getElementById(heading('基本信息').getAttribute('aria-controls')!); expect(main?.hasAttribute('inert')).toBe(true); expect(main?.getAttribute('aria-hidden')).toBe('true'); expect(model.summary).toBe('未保存的摘要') })
  it('opens the correct group before programmatically focusing a validation error',async()=>{ await mount(); heading('摘要说明').click(); await nextTick(); await properties.value?.focusTitle(); expect(heading('基本信息').getAttribute('aria-expanded')).toBe('true'); expect(document.activeElement).toBe(host.querySelector('[aria-label="文章标题"]')) })
  it('keeps edited values across repeated accordion changes',async()=>{ await mount(); const input=host.querySelector<HTMLTextAreaElement>('[aria-label="文章标题"]')!; input.value='修改后未保存'; input.dispatchEvent(new Event('input',{bubbles:true})); await nextTick(); heading('摘要说明').click(); await nextTick(); heading('基本信息').click(); await nextTick(); expect(model.title).toBe('修改后未保存'); expect(host.querySelector('[aria-label="文章标题"]')).toBe(input) })
})
