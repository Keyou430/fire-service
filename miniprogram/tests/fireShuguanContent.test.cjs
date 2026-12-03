const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const assert = require('node:assert/strict');
const test = require('node:test');
const root = path.resolve(__dirname, '..');
const read = name => fs.readFileSync(path.join(root, name), 'utf8');
const origin = 'https://fire.test';
const article = { id:'independent-article',title:'已发布标题',content:'<p>正式正文</p>',summary:'摘要',publishedAt:'2026-11-25T15:00:00+08:00',revision:2,status:'published' };
const tick = () => new Promise(setImmediate);
function harness(options={}) {
  let token=options.token === undefined ? 'current-business-token' : options.token;
  const requests=[],calls=[];
  const config={baseURL:'https://business.test',fire:{baseURL:origin,...options.fire}};
  const wx={getStorageSync:()=>token,request:req=>requests.push(req),navigateTo:req=>calls.push(req)};
  const module={exports:{}};
  vm.runInNewContext(read('utils/fireApi.js'),{module,require: name => name.endsWith('fireLog.js') ? { writeFireLog() {} } : ({ Config: config}),wx});
  if (options.authorized !== false) module.exports.setFireSessionProvider(({origin})=>({origin,accessToken:'verified-fire-session',expiresAt:new Date(Date.now()+600000).toISOString()}));
  function page(name) {
    let definition;
    vm.runInNewContext(read('packageFire/pages/'+name+'/'+name+'.js'),{Page:value=>{definition=value},wx,setTimeout,clearTimeout,Date,
      require:file=>file.endsWith('config.js')?{Config:config}:file.endsWith('fireApi.js')?module.exports:require(path.join(root,'utils',path.basename(file)))});
    definition.data=structuredClone(definition.data); definition.setData=function(value){Object.assign(this.data,value)};
    return definition;
  }
  return {api:module.exports,requests,calls,config,page,setToken:value=>{token=value}};
}
function respond(req,data=article,code=200,msg='',statusCode=200){req.success({statusCode,data:{code,msg,data}})}
function rows(items=[article],nextCursor=null){return {items,hasMore:!!nextCursor,nextCursor}}

test('application configuration retires the gray content source',()=>{
  const module={exports:{}}; vm.runInNewContext(read('config.js'),{module});
  assert.equal(module.exports.Config.fire.contentBaseURL,undefined);
  assert.equal(module.exports.Config.fire.baseURL,'');
});
test('detail reads only the independent content database with a distinct bearer',async()=>{
  const h=harness();const pending=h.api.getFireNewsDetail(article.id);await tick();const req=h.requests[0];
  assert.equal(req.url,origin+'/api/fire/v1/news/'+article.id);assert.equal(req.method,'GET');
  assert.equal(req.header.token,undefined);assert.equal(req.header.Authorization,'Bearer verified-fire-session');
  respond(req);assert.equal((await pending).content,article.content);
});
test('a legacy content source cannot reactivate gray or business fallback',async()=>{
  const h=harness({fire:{baseURL:'',contentBaseURL:'https://retired-gray.test',newsList:'/legacy/list',newsDetail:'/legacy/detail'}});
  await assert.rejects(h.api.getFireNewsDetail(article.id),e=>e.code==='FIRE_NOT_CONFIGURED');
  await assert.rejects(h.api.getFireNewsList(),e=>e.code==='FIRE_NOT_CONFIGURED');assert.equal(h.requests.length,0);
});
test('missing trusted authorization and missing original login both prevent requests',async()=>{
  const missing=harness({authorized:false});await assert.rejects(missing.api.getFireNewsList(),e=>e.code==='FIRE_NOT_CONFIGURED');assert.equal(missing.requests.length,0);
  const loggedOut=harness({token:''});await assert.rejects(loggedOut.api.getFireNewsDetail(article.id),e=>e.code===401);assert.equal(loggedOut.requests.length,0);
});
for(const baseURL of ['http://fire.test','https://fire.test/path','https://fire.test?token=secret','https://fire.test/#x'])test('invalid independent origin is blocked: '+baseURL,async()=>{
  const h=harness({fire:{baseURL}});await assert.rejects(h.api.getFireNewsDetail(article.id),e=>e.code==='FIRE_INVALID_CONFIG');assert.equal(h.requests.length,0);
});
for(const code of [401,403,'401','403'])test('business authorization failures remain visible: '+JSON.stringify(code),async()=>{
  const h=harness();const pending=h.api.getFireNewsDetail(article.id);await tick();respond(h.requests[0],null,code);
  await assert.rejects(pending,e=>e.code===Number(code));
});
test('missing content clears the detail while other failures remain retryable',async()=>{
  const h=harness();const p=h.page('newsDetail');p.onLoad({id:article.id});
  let pending=p.loadArticle();await tick();respond(h.requests.at(-1),null,404,'内容不存在',404);await pending;
  assert.equal(p.data.status,'missing');assert.equal(p.data.article,null);
  pending=p.loadArticle();await tick();h.requests.at(-1).fail();await pending;assert.equal(p.data.status,'error');
});
test('title queries keep IDs internal and safely encode login navigation',()=>{
  const h=harness(),p=h.page('home');p.updateContentTitle({detail:{value:'  消防 & 安全  '}});p.queryContent();
  assert.equal(h.calls[0].url,'/packageFire/pages/newsList/newsList?keyword='+encodeURIComponent('消防 & 安全'));
  p.updateContentTitle({detail:{value:'  '}});p.queryContent();assert.equal(h.calls.length,1);
  const n=require(path.join(root,'utils/fireNavigation.js'));
  assert.equal(n.buildFireLoginPath('fireNewsList','消防 & 安全'),'/pages/login/login?redirect=fireNewsList&keyword='+encodeURIComponent('消防 & 安全'));
});
test('independent title search uses trimmed keywords and opaque cursor pagination',async()=>{
  const h=harness();let pending=h.api.getFireNewsList(1,10,' 消防 & 安全 ');await tick();const req=h.requests[0];
  assert.equal(req.url,origin+'/api/fire/v1/news');assert.deepEqual(JSON.parse(JSON.stringify(req.data)),{pageSize:10,keyword:'消防 & 安全'});
  respond(req,rows([article],'opaque-next'));assert.equal((await pending).nextCursor,'opaque-next');
  pending=h.api.getFireNewsList('opaque-next',10,'消防 & 安全');await tick();assert.equal(h.requests[1].data.cursor,'opaque-next');respond(h.requests[1],rows([]));assert.equal((await pending).hasMore,false);
});
test('invalid keyword, page size and cursor never initiate a request',async()=>{
  const h=harness();for(const args of [[1,10,'字'.repeat(81)],[1,10,null],[0,10,'消防'],[2,10,'消防'],[1,51,'消防'],['x'.repeat(65),10,'消防']])await assert.rejects(h.api.getFireNewsList(...args),e=>e.code==='FIRE_INVALID_DATA');
  assert.equal(h.requests.length,0);
});
test('malformed independent rows and pagination are rejected',async()=>{
  const h=harness();for(const value of [{items:[{id:'x'}],hasMore:false},{items:[],hasMore:'false'},{items:[article],hasMore:true},{list:[article],total:1}]){
    const pending=h.api.getFireNewsList();await tick();respond(h.requests.at(-1),value);await assert.rejects(pending,e=>e.code==='FIRE_INVALID_DATA');
  }
});
test('account change rejects a prior response',async()=>{
  const h=harness();const pending=h.api.getFireNewsList(1,10,'消防');await tick();h.setToken('other-account');respond(h.requests[0],rows());await assert.rejects(pending,e=>e.code===401);
});
test('title result Page keeps keyword and opaque cursor while appending and opening a record',async()=>{
  const h=harness(),p=h.page('newsList');p.onLoad({keyword:'消防'});
  let pending=p.reloadNews();await tick();respond(h.requests[0],rows([article],'next-page'));await pending;
  pending=p.loadMore();await tick();assert.equal(h.requests[1].data.keyword,'消防');assert.equal(h.requests[1].data.cursor,'next-page');
  respond(h.requests[1],rows([{...article,id:'second'}]));await pending;assert.equal(p.data.items.length,2);assert.equal(p.data.hasMore,false);
  p.openArticle({currentTarget:{dataset:{id:'second'}}});assert.equal(h.calls[0].url,'/packageFire/pages/newsDetail/newsDetail?id=second');
});
test('changing title discards previous query responses and show-all clears filtering',async()=>{
  const h=harness(),p=h.page('newsList');p.onLoad({keyword:'旧标题'});const old=p.reloadNews();await tick();
  p.updateKeyword({detail:{value:' 新标题 '}});const latest=p.searchNews();await tick();assert.equal(h.requests[1].data.keyword,'新标题');
  respond(h.requests[1],rows([]));await latest;respond(h.requests[0],rows());await old;assert.equal(p.data.items.length,0);assert.equal(p.data.queryKeyword,'新标题');
  p.login();assert.equal(h.calls[0].url,'/pages/login/login?redirect=fireNewsList&keyword='+encodeURIComponent('新标题'));
  const all=p.showAllNews();await tick();assert.equal(h.requests[2].data.keyword,undefined);respond(h.requests[2],rows([]));await all;assert.equal(p.data.queryKeyword,'');
});


test('native WeChat encoded title is decoded once before enforcing the 80-character search limit', async()=>{
  const h=harness(),p=h.page('newsList'),keyword='消防 & 安全 '.repeat(10).trim();
  p.onLoad({keyword:encodeURIComponent(keyword)});
  assert.equal(p.data.keyword,keyword.slice(0,80));
  const pending=p.reloadNews();await tick();assert.equal(h.requests.at(-1).data.keyword,keyword.slice(0,80));
  respond(h.requests.at(-1),{items:[],hasMore:false,nextCursor:null});await pending;
});
test('native detail IDs decode once and literal or malformed percent input does not crash',()=>{
  const h=harness(),detail=h.page('newsDetail');detail.onLoad({id:encodeURIComponent('article & 1')});assert.equal(detail.data.id,'article & 1');
  const {decodeFireParam}=require('../utils/fireNavigation.js');
  assert.equal(decodeFireParam('%2526'),'%26');assert.equal(decodeFireParam('100% 安全'),'100% 安全');assert.equal(decodeFireParam(undefined),'');
});
