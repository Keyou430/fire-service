const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const assert = require('node:assert/strict');
const test = require('node:test');
const source = fs.readFileSync(path.join(__dirname, '../utils/fireApi.js'), 'utf8');
function harness(options = {}) {
  const requests = [];
  const profile = { origin: 'https://127.0.0.1:8766', accessToken: 'local-reader-only', expiresAt: new Date(Date.now() + 600000).toISOString(), ...options.profile };
  const module = { exports: {} };
  const wx = {
    getAccountInfoSync: () => ({ miniProgram: { envVersion: options.envVersion || 'develop' } }),
    getDeviceInfo: () => ({ platform: options.platform || 'devtools' }),
    getStorageSync: key => key === 'token' ? options.businessToken || '' : key === 'fireLocalTestSession' && options.enabled !== false ? profile : '',
    getImageInfo: options.getImageInfo,
    downloadFile: options.downloadFile,
    request: request => { requests.push(request); request.success({ statusCode: 200, data: { code: 200, data: options.response || { items: [], hasMore: false, nextCursor: null } } }); }
  };
  vm.runInNewContext(source, { module, wx, require: name => name.endsWith('fireLog.js') ? { writeFireLog() {} } : ({ Config: options.config || { fire: {} } }) });
  return { api: module.exports, requests };
}
test('explicit local simulator profile reads the actual independent API without a business login', async () => {
  const h = harness(); await h.api.getFireNewsList();
  assert.equal(h.requests.length, 1); const request = h.requests[0];
  assert.equal(request.url, 'https://127.0.0.1:8766/api/fire/v1/news');
  assert.equal(request.method, 'GET'); assert.equal(request.header.Authorization, 'Bearer local-reader-only'); assert.equal(request.header.token, undefined);
});
for (const options of [{ platform: 'ios' }, { platform: 'android' }, { envVersion: 'release' }, { envVersion: 'trial' }, { enabled: false }, { profile: { origin: 'https://external.test' } }]) {
  test('local profile cannot enable access outside the explicit simulator scope: ' + JSON.stringify(options), async () => {
    const h = harness(options); await assert.rejects(h.api.getFireNewsList(), error => error.code === 'FIRE_NOT_CONFIGURED'); assert.equal(h.requests.length, 0);
  });
}
test('expired local profile remains unauthorized', async () => {
  const h = harness({ profile: { expiresAt: '2000-01-01T00:00:00Z' } });
  await assert.rejects(h.api.getFireNewsList(), error => error.code === 401); assert.equal(h.requests.length, 0);
});


test('local native image loading preserves the authorized source and renders its actual temporary file', async()=>{
  const sources=[],remote='https://127.0.0.1:8766/api/fire/files/local-grant';
  const h=harness({response:{id:'image-a',title:'图片',content:'<p>正文</p><img src="'+remote+'">'},getImageInfo:options=>{sources.push(options.src);options.success({path:'http://tmp/actual-local-image.png'})}});
  const value=await h.api.getFireNewsDetail('image-a');
  assert.deepEqual(sources,[remote]);assert.equal(value.content,'<p>正文</p><img style="max-width:100%;height:auto;display:block" src="http://tmp/actual-local-image.png">');
});
test('local image failure is explicit rather than silently accepting a broken rendered picture',async()=>{
  const h=harness({response:{id:'image-a',title:'图片',content:'<img src="https://127.0.0.1:8766/api/fire/files/local-grant">'},getImageInfo:options=>options.fail({})});
  await assert.rejects(h.api.getFireNewsDetail('image-a'),error=>error.code==='FIRE_NETWORK_ERROR');
});
test('production authorized reads never enter the local native-image compatibility path',async()=>{
  let nativeCalls=0;const content='<img src="https://127.0.0.1:8766/api/fire/files/local-grant">';
  const h=harness({platform:'ios',config:{fire:{baseURL:'https://fire.example.test'}},businessToken:'original-business',response:{id:'image-a',title:'图片',content},getImageInfo:()=>nativeCalls++});
  h.api.setFireSessionProvider(()=>({origin:'https://fire.example.test',accessToken:'separate-fire-session',expiresAt:new Date(Date.now()+600000).toISOString()}));
  assert.equal((await h.api.getFireNewsDetail('image-a')).content,content);assert.equal(nativeCalls,0);
});

test('local floor maps preserve version metadata and render the authorized native image file',async()=>{
  const sources=[],remote='https://127.0.0.1:8766/api/fire/files/floor-grant';
  const h=harness({response:{id:'floor-v2',floorId:'28F',version:'2',imageUrl:remote,expiresAt:'2030-01-01T00:00:00Z'},getImageInfo:options=>{sources.push(options.src);options.success({path:'http://tmp/actual-floor-v2.png'})}});
  const value=await h.api.getFireFloorMap('28F');
  assert.deepEqual(sources,[remote]);assert.equal(value.imageUrl,'http://tmp/actual-floor-v2.png');assert.equal(value.version,'2');assert.equal(value.expiresAt,'2030-01-01T00:00:00Z');
});
test('local floor image failure is explicit and does not report a ready usable map',async()=>{
  const h=harness({response:{id:'floor-v2',version:'2',imageUrl:'https://127.0.0.1:8766/api/fire/files/floor-grant'},getImageInfo:options=>options.fail({})});
  await assert.rejects(h.api.getFireFloorMap('28F'),error=>error.code==='FIRE_NETWORK_ERROR');
});
test('local floor image loading rejects an unrelated origin before invoking native image APIs',async()=>{
  let calls=0;const h=harness({response:{imageUrl:'https://external.test/private.png'},getImageInfo:()=>calls++});
  await assert.rejects(h.api.getFireFloorMap('28F'),error=>error.code==='FIRE_INVALID_DATA');assert.equal(calls,0);
});

test('production floor data cannot impersonate a trusted local native-image response',async()=>{
  let calls=0;const h=harness({platform:'ios',config:{fire:{baseURL:'https://fire.example.test'}},businessToken:'original-business',response:{floorId:'28F',version:'2',imageUrl:'http://tmp/forged.png'},getImageInfo:()=>calls++});
  h.api.setFireSessionProvider(()=>({origin:'https://fire.example.test',accessToken:'separate-fire-session',expiresAt:new Date(Date.now()+600000).toISOString()}));
  await assert.rejects(h.api.getFireFloorMap('28F'),error=>error.code==='FIRE_INVALID_DATA');assert.equal(calls,0);
});

test('local simulator video uses a verified native temporary file', async () => {
  const src='https://127.0.0.1:8766/api/fire/files/test-video-grant';let calls=0;
  const h=harness({response:{id:'video',title:'视频',content:'<video src="'+src+'"></video>'},downloadFile:options=>{calls++;assert.equal(options.url,src);options.success({statusCode:200,tempFilePath:'http://tmp/fire-video.mp4'});}});
  const item=await h.api.getFireNewsDetail('video');assert.equal(calls,1);assert.ok(item.content.includes(src));assert.equal(h.api.resolveFireVideoSource(src),'http://tmp/fire-video.mp4');
});
test('local video download failures do not produce playable native paths',async()=>{
  const src='https://127.0.0.1:8766/api/fire/files/test-video-grant';
  const h=harness({response:{id:'video',title:'视频',content:'<video src="'+src+'"></video>'},downloadFile:options=>options.success({statusCode:403,tempFilePath:'http://tmp/bad.mp4'})});
  await assert.rejects(h.api.getFireNewsDetail('video'),error=>error.code==='FIRE_NETWORK_ERROR');assert.equal(h.api.resolveFireVideoSource(src),src);
});
test('production video remains HTTPS streaming without local downloads',async()=>{
  let calls=0;const src='https://fire.example.test/api/fire/files/video-grant';
  const h=harness({platform:'ios',businessToken:'original-business',config:{fire:{baseURL:'https://fire.example.test'}},response:{id:'video',title:'视频',content:'<video src="'+src+'"></video>'},downloadFile:()=>calls++});
  h.api.setFireSessionProvider(()=>({origin:'https://fire.example.test',accessToken:'separate-fire-session',expiresAt:new Date(Date.now()+600000).toISOString()}));
  await h.api.getFireNewsDetail('video');assert.equal(calls,0);assert.equal(h.api.resolveFireVideoSource(src),src);
});
