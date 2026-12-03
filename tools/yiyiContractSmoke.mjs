// Isolated static-build contract check: every browser request is intercepted.
import assert from 'node:assert/strict'
import fs from 'node:fs/promises'
import path from 'node:path'
import { createRequire } from 'node:module'
import { fileURLToPath } from 'node:url'
const require = createRequire(import.meta.url)
const { chromium } = require(process.env.FIRE_PERF_PLAYWRIGHT || 'playwright')
const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')
const dist = path.join(root, 'admin-web/dist'), output = process.env.FIRE_YIYI_SMOKE_OUTPUT
if (!output) throw Error('FIRE_YIYI_SMOKE_OUTPUT must be a fresh evidence directory')
await fs.mkdir(output)
const origin = 'https://yiyi-contract.fire.test'
const article = { id:'a'.repeat(32), title:'隔离邑邑接口测试', summary:'仅用于模拟', content:'<p>完整消防安全正文</p>', kind:'news', revision:1, publishedRevision:1, publishedAt:'2026-12-03T00:00:00Z', publicationBatch:'', publicationVersion:2, publicationReason:'', status:'published' }
const task = { id:'b'.repeat(32), articleId:article.id, publishedRevision:1, publicationVersion:2, title:article.title, scopeLabel:'上游后端配置', totalCount:2, eligibleCount:null, unboundCount:null, status:'partial', scheduledAt:null, startedAt:'2026-12-03T00:00:00Z', createdAt:'2026-12-03T00:00:00Z', acceptedCount:1, failedCount:1, unknownCount:0, reason:'部分消息可能已送达', providerTaskId:'isolated-upstream-task', notifyAccounts:['fake-a','fake-b'], notifyOk:['fake-a'], notifyFail:['fake-b'], deliveryMayBePartial:true, upstreamQueryAvailable:false }
const notificationText = '《' + article.title + '》\n完整消防安全正文（如图）'
let submitted = false
const report = { isolated:true, serverStarted:false, external:[], errors:[], calls:[], passed:false }
const browser = await chromium.launch({ headless:true, ...(process.env.FIRE_CHROME_EXECUTABLE ? { executablePath:process.env.FIRE_CHROME_EXECUTABLE } : {}) })
const context = await browser.newContext({ locale:'zh-CN' })
await context.route('**/*', async route => {
  const request = route.request(), url = new URL(request.url()), method = request.method()
  if (url.origin !== origin) { report.external.push(url.origin); return route.abort() }
  const ok = data => route.fulfill({status:200,json:{code:200,data}})
  if (url.pathname.startsWith('/api/fire/admin/v1')) {
    const endpoint = url.pathname.slice('/api/fire/admin/v1'.length)
    report.calls.push({method,endpoint})
    if (method === 'GET') {
      if (endpoint === '/session') return ok({subjectId:'ISOLATED',organization:'isolated',permissions:['fire.content.edit','fire.content.publish','fire.content.send','fire.read'],permissionsVersion:'isolated',csrfToken:'not-a-real-csrf'})
      if (endpoint === '/integrations') return ok({identity:'not_connected',externalWeather:'not_connected',shuguanNotifications:'not_connected'})
      if (endpoint === '/articles') return ok({items:[article],hasMore:false,nextCursor:null})
      if (endpoint === '/articles/'+article.id) return ok(article)
      if (endpoint === '/articles/'+article.id+'/links') return ok({weather:null,notices:[],noticeIds:[]})
      if (endpoint === '/manual-yiyi/capabilities') return ok({available:true,reason:'',recipientPolicy:'configured',immediateOnly:true})
      if (endpoint === '/articles/'+article.id+'/yiyi/tasks' || endpoint === '/manual-yiyi/tasks') return ok({items:submitted?[task]:[]})
      if (endpoint === '/manual-yiyi/tasks/'+task.id) return ok(task)
    }
    if (method === 'POST' && endpoint === '/articles/'+article.id+'/yiyi/previews') {
      assert.deepEqual(request.postDataJSON(),{publishedRevision:1,publicationVersion:2,scope:'configured'})
      return ok({id:'preview-test',articleId:article.id,title:article.title,publishedRevision:1,publicationVersion:2,scope:'configured',scopeLabel:'由后端配置',totalCount:null,eligibleCount:null,unboundCount:null,expiresAt:'2099-01-01T00:00:00Z',scheduledAt:null,textCodePoints:Array.from(notificationText).length,notificationText,attachmentType:'image',messageCount:2})
    }
    if (method === 'POST' && endpoint === '/manual-yiyi/previews/preview-test/confirm') {
      const body = request.postDataJSON()
      assert.deepEqual(Object.keys(body).sort(),['confirm','requestKey'])
      assert.equal(body.confirm,true); assert.match(body.requestKey,/^[a-f0-9]{32}$/)
      assert.equal(submitted,false); submitted = true
      return ok(task)
    }
    report.errors.push('Unexpected API '+method+' '+endpoint)
    return route.fulfill({status:501,json:{code:501,msg:'No isolated fixture'}})
  }
  if (!['GET','HEAD'].includes(method)) { report.errors.push('Unexpected non-read static request'); return route.abort() }
  const relative = url.pathname === '/admin/' ? 'index.html' : url.pathname.replace(/^\/admin\//,'')
  const file = path.resolve(dist,relative)
  if (!file.startsWith(dist+path.sep)) return route.abort()
  try { return route.fulfill({status:200,contentType:file.endsWith('.js')?'text/javascript':file.endsWith('.css')?'text/css':'text/html',body:await fs.readFile(file)}) }
  catch { report.errors.push('Missing static '+relative); return route.abort() }
})
const page = await context.newPage()
page.setDefaultTimeout(10000)
page.on('pageerror',error=>report.errors.push(error.message))
try {
  await page.setViewportSize({width:1440,height:1000})
  await page.goto(origin+'/admin/')
  await page.getByRole('tab',{name:'资讯与固定宣导',exact:true}).waitFor()
  await page.getByRole('button',{name:/^内容列表/}).click()
  await page.locator('.article-item').filter({hasText:article.title}).click()
  await page.getByRole('button',{name:'邑邑发送',exact:true}).click()
  assert.equal(await page.getByRole('menuitem',{name:'定时发送',exact:true}).count(),0)
  await page.getByRole('menuitem',{name:'立即邑邑发送',exact:true}).click()
  const dialog = page.getByRole('dialog',{name:'邑邑发送',exact:true})
  await dialog.getByRole('button',{name:'同步并核对发送内容',exact:true}).click()
  await dialog.getByRole('region',{name:'发送前核对'}).waitFor().catch(()=>dialog.locator('[aria-label="发送前核对"]').waitFor())
  assert.match(await dialog.innerText(),/总人数：未知/)
  assert.equal(await dialog.locator('.yiyi-notification-text').innerText(),notificationText)
  assert.match(await dialog.innerText(),/第2条附件：图片/)
  assert.match(await dialog.innerText(),/消息条数：2/)
  assert.equal(await dialog.locator('input[type="radio"],input[type="checkbox"]').count(),0)
  await dialog.getByRole('button',{name:'确认立即发送',exact:true}).click()
  await dialog.getByText('上游报告部分成功',{exact:true}).first().waitFor()
  assert.match(await dialog.innerText(),/部分消息仍可能已经送达/)
  await dialog.getByRole('button',{name:'查询本地记录',exact:true}).click()
  await page.waitForFunction(()=>!document.querySelector('.yiyi-send .el-button.is-loading'))
  assert.equal(report.calls.filter(call=>call.method==='POST').length,2)
  assert.equal(report.calls.some(call=>call.endpoint.includes('/members') || call.endpoint.includes('/refresh') || call.endpoint.includes('local-test-yiyi')),false)
  assert.equal(report.external.length,0); assert.equal(report.errors.length,0)
  await page.screenshot({path:path.join(output,'configured-yiyi.png'),fullPage:true})
  report.passed = true
} finally {
  await fs.writeFile(path.join(output,'result.json'),JSON.stringify(report,null,2))
  await browser.close()
}
console.log(JSON.stringify(report,null,2))
