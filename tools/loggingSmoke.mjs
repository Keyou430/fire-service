// Explicit write-enabled smoke test; exclusively for the isolated LAN publication lab.
import assert from 'node:assert/strict'
import fs from 'node:fs/promises'
import path from 'node:path'
import { createRequire } from 'node:module'
const require = createRequire(import.meta.url)
const { chromium } = require(process.env.FIRE_PERF_PLAYWRIGHT || 'playwright')
const configPath = process.env.FIRE_LAB_CONFIG
if (!configPath) throw Error('FIRE_LAB_CONFIG must point to the explicit isolated publication lab configuration')
const config = JSON.parse(await fs.readFile(configPath, 'utf8'))
if (config.mode !== 'isolated_lan_publication_test' || config.expires_at * 1000 <= Date.now()) throw Error('An active isolated lab is required')
const origin = new URL(config.origin).origin
if (!/^http:\/\/(?:[0-9]{1,3}\.){3}[0-9]{1,3}:5174$/.test(origin)) throw Error('Use the documented isolated LAN test origin')
const report = { isolated:true, productionDataAccessed:false, checks:[], errors:[], passed:false }
const browser = await chromium.launch({ headless:true, ...(process.env.FIRE_CHROME_EXECUTABLE ? { executablePath:process.env.FIRE_CHROME_EXECUTABLE } : {}) })
const context = await browser.newContext({ viewport:{width:1536,height:960}, locale:'zh-CN' })
await context.route('**/*', async route => {
  const url = new URL(route.request().url())
  if (!['data:','blob:'].includes(url.protocol) && url.origin !== origin) { report.errors.push('Unexpected external request'); return route.abort() }
  return route.continue()
})
const page = await context.newPage()
page.on('pageerror', error => report.errors.push(error.message))
try {
  await page.goto(origin+'/auth/lan-test/access/'+config.access_token)
  assert.equal(page.url(),origin+'/')
  const frame = page.frameLocator('iframe')
  await frame.getByRole('tab',{name:'资讯与固定宣导',exact:true}).waitFor()
  assert.equal(await frame.getByRole('tab').count(),5)
  await frame.getByRole('button',{name:'新建消防资讯',exact:true}).click()
  const title = '【日志验收】'+new Date().toISOString()
  await frame.getByRole('textbox',{name:'文章标题',exact:true}).fill(title)
  await frame.locator('.tiptap').fill('仅用于独立测试库的日志验收，完成后撤回。')
  const saved = page.waitForResponse(response=>response.url()===origin+'/api/fire/admin/v1/articles' && response.request().method()==='POST')
  await frame.getByRole('button',{name:'保存草稿',exact:true}).click()
  const saveResponse = await saved
  assert.equal(saveResponse.status(),200)
  const article = (await saveResponse.json()).data
  const transition = async action => {
    const result = page.waitForResponse(response=>response.url()===origin+'/api/fire/admin/v1/articles/'+article.id+'/'+action && response.request().method()==='POST')
    if (action === 'publish') await frame.getByRole('button',{name:'发布',exact:true}).click()
    else { await frame.getByRole('button',{name:'已发布',exact:true}).click(); await frame.getByRole('menuitem',{name:'撤回发布',exact:true}).click() }
    await frame.locator('.el-message-box .el-message-box__btns button').last().click()
    const response = await result
    assert.equal(response.status(),200)
    return (await response.json()).data
  }
  assert.equal((await transition('publish')).status,'published')
  assert.equal((await transition('withdraw')).status,'draft')
  report.checks.push({name:'real-save-publish-withdraw',passed:true})
  await frame.getByRole('tab',{name:'运行监测',exact:true}).click()
  const audit = frame.getByRole('region',{name:'操作审计日志',exact:true})
  await audit.getByRole('heading',{name:'操作审计日志'}).waitFor()
  await audit.getByRole('textbox',{name:'日志对象ID',exact:true}).fill(article.id)
  await audit.getByRole('button',{name:'查询日志',exact:true}).click()
  await audit.locator('tbody tr').filter({hasText:article.id}).first().waitFor()
  assert.equal(await audit.locator('tbody tr').count(),3)
  await audit.getByLabel('日志操作类型',{exact:true}).selectOption('article.publish')
  const filtered = page.waitForResponse(response=>response.url().includes('/audit-logs?') && response.url().includes('action=article.publish'))
  await audit.getByRole('button',{name:'查询日志',exact:true}).click()
  assert.equal((await filtered).status(),200)
  await audit.locator('tbody tr').filter({hasText:'立即发布'}).waitFor()
  assert.equal(await audit.locator('tbody tr').count(),1)
  report.checks.push({name:'runtime-audit-visible-filtered-without-new-top-tab',passed:true})
  const session = (await (await context.request.get(origin+'/api/fire/admin/v1/session')).json()).data
  const failure = await context.request.post(origin+'/api/fire/admin/v1/articles', {headers:{Origin:origin,'X-CSRF-Token':session.csrfToken},data:{title:' ',content:'DO_NOT_LOG_SENSITIVE_TEST_BODY'}})
  assert.equal(failure.status(),422)
  const error = await failure.json()
  assert.match(error.requestId,/^[a-f0-9]{32}$/)
  assert.equal(error.requestId,failure.headers()['x-request-id'])
  const logText = await fs.readFile(path.join(config.data_dir,'logs/requests.jsonl'),'utf8')
  assert.ok(!logText.includes('DO_NOT_LOG_SENSITIVE_TEST_BODY'))
  assert.ok(!logText.includes(config.access_token))
  assert.ok(!logText.includes(session.csrfToken))
  const request = logText.split('\n').filter(Boolean).map(line=>JSON.parse(line)).find(row=>row.requestId===error.requestId)
  assert.equal(request.errorKey,'validation_failed')
  assert.equal(request.level,'warn')
  report.checks.push({name:'failed-request-id-correlates-with-redacted-request-file',passed:true})
  assert.deepEqual(report.errors,[])
  const directory = path.join(path.dirname(configPath),'logging-verification')
  await fs.mkdir(directory,{recursive:true})
  await page.screenshot({path:path.join(directory,'audit-panel.png'),fullPage:true})
  report.passed=true
  await fs.writeFile(path.join(directory,'result.json'),JSON.stringify(report,null,2))
} finally { await browser.close() }
console.log(JSON.stringify(report,null,2))
