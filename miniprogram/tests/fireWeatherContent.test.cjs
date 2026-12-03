const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const test = require('node:test');
const assert = require('node:assert/strict');
const root = path.resolve(__dirname, '..');
const read = file => fs.readFileSync(path.join(root, file), 'utf8');
const id = 'a'.repeat(32);
function apiHarness() {
  const requests = [];
  const module = { exports: {} };
  const wx = { getStorageSync: () => 'business-token', request: value => requests.push(value) };
  vm.runInNewContext(read('utils/fireApi.js'), { module, wx, require: name => name.endsWith('fireLog.js') ? { writeFireLog() {} } : ({ Config: { fire: { baseURL: 'https://fire.test' } } }) });
  module.exports.setFireSessionProvider(() => ({ origin: 'https://fire.test', accessToken: 'trusted-fire', expiresAt: new Date(Date.now()+600000).toISOString() }));
  return { api: module.exports, requests };
}
const tick = () => new Promise(resolve => setImmediate(resolve));
test('linkage uses read-only trusted session and validates notice ids', async () => {
  const h = apiHarness(); const pending = h.api.getFireArticleLinks(id); await tick();
  const req = h.requests[0];
  assert.equal(req.url, 'https://fire.test/api/fire/v1/news/'+id+'/links');
  assert.equal(req.method,'GET'); assert.equal(req.header.Authorization,'Bearer trusted-fire');
  req.success({ statusCode:200, data:{code:200,data:{weather:null,notices:[{id:null,title:'已撤回',available:false,reason:'不可读'}],noticeIds:[]}} });
  assert.equal((await pending).notices[0].id,null);
  const malformed = h.api.getFireArticleLinks(id); await tick();
  h.requests[1].success({statusCode:200,data:{code:200,data:{weather:null,notices:[{id:'https://evil.test',title:'错误链接',available:true}]}}});
  await assert.rejects(malformed,e=>e.code==='FIRE_INVALID_DATA');
});
test('detail displays source failure separately and opens only available notices', async () => {
  let page; const navigated=[];
  const wx={getStorageSync:()=> 'token',navigateTo:v=>navigated.push(v)};
  vm.runInNewContext(read('packageFire/pages/newsDetail/newsDetail.js'),{
    Page:v=>page=v,wx,Date,setTimeout,clearTimeout,
    require:file=>file.endsWith('config.js')?{Config:{fire:{baseURL:'https://fire.test'}}}:file.endsWith('fireApi.js')?{getFireNewsDetail:async()=>({id,title:'已发布历史资讯',content:'<p>正文</p>'}),getFireArticleLinks:async()=>{throw Error('网络错误')}}:require(path.join(root,'utils',path.basename(file)))
  });
  page.setData=function(value){Object.assign(this.data,value)};
  page.onLoad({id});await page.loadArticle();await tick();
  assert.equal(page.data.status,'ready');assert.match(page.data.linksError,/不可核验/);
  page.data.links={notices:[{id,available:false}]};page.openNotice({currentTarget:{dataset:{id}}});assert.equal(navigated.length,0);
  page.data.links.notices[0].available=true;page.openNotice({currentTarget:{dataset:{id}}});assert.equal(navigated[0].url,'/packageFire/pages/newsDetail/newsDetail?id='+id);
});
test('late linkage response is ignored after account or page changes', async()=>{
  let page,resolve; let token='one';
  const wx={getStorageSync:()=>token};
  vm.runInNewContext(read('packageFire/pages/newsDetail/newsDetail.js'),{Page:v=>page=v,wx,Date,setTimeout,clearTimeout,
    require:file=>file.endsWith('config.js')?{Config:{}}:file.endsWith('fireApi.js')?{getFireArticleLinks:()=>new Promise(r=>resolve=r)}:require(path.join(root,'utils',path.basename(file)))});
  page.setData=function(v){Object.assign(this.data,v)};page.data.id=id;page._requestVersion=1;
  const pending=page.loadLinks(1,'one');token='two';resolve({weather:null,notices:[]});await pending;
  assert.equal(page.data.links,null);
});
