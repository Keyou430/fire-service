const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const source = file => fs.readFileSync(path.join(__dirname,'..','utils',file),'utf8');
function logger() {
  const output=[], module={exports:{}};
  vm.runInNewContext(source('fireLog.js'), {module, Date, console:Object.fromEntries(['debug','info','warn','error'].map(level=>[level,(...args)=>output.push(args)]))});
  return {api:module.exports,output};
}
test('safe allowlist drops arbitrary secrets, URLs and raw errors',()=>{
  const h=logger();h.api.writeFireLog('warn','request.failed',{operation:'newsDetail',requestId:'a'.repeat(32),code:403,status:403,durationMs:20,token:'secret-token',url:'https://secret/?token=x',body:'secret-html',error:'secret-error'});
  const text=JSON.stringify(h.api.getFireLogs());assert.ok(!text.includes('secret'));assert.equal(h.output.length,1);assert.equal(h.api.getFireLogs()[0].requestId,'a'.repeat(32));
  h.api.writeFireLog('error','request.failed',{operation:'https://secret/',requestId:'secret',code:'secret'});
  assert.equal(h.api.getFireLogs()[1].operation,'unknown');assert.ok(!JSON.stringify(h.api.getFireLogs()).includes('secret'));
});
test('normal requests are quiet by default and explicit debug remains available',()=>{
  const h=logger();h.api.writeFireLog('debug','request.success',{operation:'newsList',status:200});assert.equal(h.output.length,0);assert.equal(h.api.getFireLogs().length,1);
  h.api.setFireLogLevel('debug');h.api.writeFireLog('debug','request.success',{operation:'newsList',status:200});assert.equal(h.output.length,1);
});
test('identical warnings are coalesced without retaining request credentials',()=>{
  const h=logger();for(let i=0;i<10;i++)h.api.writeFireLog('warn','request.failed',{operation:'newsList',code:401,requestId:i.toString(16).padStart(32,'0')});
  assert.equal(h.api.getFireLogs().length,1);assert.equal(h.api.getFireLogs()[0].suppressed,9);assert.equal(h.output.length,1);
});
test('diagnostic ring is bounded, copies cannot mutate it, clear removes records',()=>{
  const h=logger();for(let i=0;i<180;i++)h.api.writeFireLog('debug','request.success',{operation:'newsList',durationMs:i});assert.equal(h.api.getFireLogs().length,100);
  const copy=h.api.getFireLogs();copy[0].level='secret';assert.equal(h.api.getFireLogs()[0].level,'debug');h.api.clearFireLogs();assert.equal(h.api.getFireLogs().length,0);
});
test('console failures never break diagnostics',()=>{
  const module={exports:{}};vm.runInNewContext(source('fireLog.js'),{module,Date,console:{warn(){throw Error('console unavailable')}}});assert.doesNotThrow(()=>module.exports.writeFireLog('warn','request.failed',{operation:'newsList'}));
});
function transport() {
  const h=logger(), requests=[];const config={fire:{baseURL:'https://fire.test'}};const module={exports:{}};
  const wx={getStorageSync:()=> 'business-secret',request:request=>requests.push(request)};
  vm.runInNewContext(source('fireApi.js'),{module,Date,wx,require:name=>name.endsWith('fireLog.js')?h.api:{Config:config}});
  module.exports.setFireSessionProvider(()=>({origin:'https://fire.test',accessToken:'fire-secret',expiresAt:new Date(Date.now()+60000).toISOString()}));
  return {...h,requests,transport:module.exports,config};
}
const tick=()=>new Promise(resolve=>setImmediate(resolve));
test('failed response retains request id but not response message or token in logs',async()=>{
  const h=transport(), pending=h.transport.getFireNewsList();await tick();h.requests[0].success({statusCode:403,header:{'x-request-id':'b'.repeat(32)},data:{code:403,msg:'secret-response-message'}});
  await assert.rejects(pending,error=>error.code===403 && error.requestId==='b'.repeat(32));const text=JSON.stringify(h.api.getFireLogs());assert.ok(text.includes('b'.repeat(32)));assert.ok(!text.includes('secret'));
});
test('success keeps existing data and does not flood the console',async()=>{
  const h=transport(),pending=h.transport.getFireNewsList();await tick();h.requests[0].success({statusCode:200,header:{'X-Request-Id':'c'.repeat(32)},data:{code:200,data:{items:[],hasMore:false}}});assert.equal((await pending).hasMore,false);assert.equal(h.output.length,0);assert.equal(h.api.getFireLogs()[0].requestId,'c'.repeat(32));
});
test('configuration and network failures are distinguishable and no id is fabricated',async()=>{
  const h=transport();h.config.fire.baseURL='';await assert.rejects(h.transport.getFireNewsList(),error=>error.code==='FIRE_NOT_CONFIGURED');assert.equal(h.requests.length,0);assert.equal(h.api.getFireLogs()[0].code,'FIRE_NOT_CONFIGURED');
  h.config.fire.baseURL='https://fire.test';const pending=h.transport.getFireNewsList();await tick();h.requests[0].fail({errMsg:'secret-url'});await assert.rejects(pending,error=>error.code==='FIRE_NETWORK_ERROR');assert.ok(!JSON.stringify(h.api.getFireLogs()).includes('secret'));
});
