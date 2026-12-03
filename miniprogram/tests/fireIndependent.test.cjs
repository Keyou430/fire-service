const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const assert = require('node:assert/strict');
const test = require('node:test');
const root = path.resolve(__dirname, '..');
const read = file => fs.readFileSync(path.join(root, file), 'utf8');
function harness() {
  const requests = [], timers = new Map(); let token = 'original-business-session', id = 0, account = 0;
  const config = { baseURL: 'https://business.test', fire: { baseURL: 'https://fire.test' } };
  const wx = { getStorageSync: () => token, request: req => requests.push(req), previewImage: req => requests.push(req) };
  const module = { exports: {} };
  vm.runInNewContext(read('utils/fireApi.js'), { module, require: name => name.endsWith('fireLog.js') ? { writeFireLog() {} } : ({ Config: config }), wx });
  const api = module.exports;
  function page(name, injected = api) {
    let definition;
    vm.runInNewContext(read('packageFire/pages/' + name + '/' + name + '.js'), {
      Page: value => { definition = value; }, wx, Date,
      setTimeout: (fn, ms) => { timers.set(++id, { fn, ms }); return id; }, clearTimeout: key => timers.delete(key),
      require: name => name.endsWith('config.js') ? { Config: config } : name.endsWith('fireApi.js') ? injected : require(path.join(root, 'utils', path.basename(name)))
    });
    definition.data = structuredClone(definition.data);
    definition.setData = function(data, cb) { Object.assign(this.data, data); cb?.(); };
    return definition;
  }
  return { api, config, requests, timers, page, changeAccount: () => { token = 'new-business-session-' + (++account); } };
}
const session = () => ({ origin: 'https://fire.test', accessToken: 'verified-fire-session', expiresAt: new Date(Date.now()+600000).toISOString() });
const row = id => ({ id, title: id, content: '<p>已发布内容</p>' });
const respond = (req, data) => req.success({ statusCode: 200, data: { code: 200, data } });
const tick = () => new Promise(resolve => setImmediate(resolve));

test('independent service remains disabled until trusted session provider is wired', async () => {
  const h = harness();
  await assert.rejects(h.api.getFireNewsList(1), e => e.code === 'FIRE_NOT_CONFIGURED');
  assert.equal(h.requests.length, 0);
});

test('independent contract uses bearer only, paths and opaque cursors', async () => {
  const h = harness(); h.api.setFireSessionProvider(session);
  let pending = h.api.getFireNewsList('opaque-cursor'); await tick();
  let req = h.requests.at(-1);
  assert.equal(req.url, 'https://fire.test/api/fire/v1/news');
  assert.equal(req.header.Authorization, 'Bearer verified-fire-session'); assert.equal(req.header.token, undefined);
  assert.equal(req.data.cursor, 'opaque-cursor'); assert.equal(req.data.page, undefined);
  respond(req, { items: [row('a')], hasMore: true, nextCursor: 'next-cursor' });
  assert.equal((await pending).nextCursor, 'next-cursor');
  pending = h.api.getFireNewsDetail('a & 1'); await tick(); req = h.requests.at(-1);
  assert.equal(req.url, 'https://fire.test/api/fire/v1/news/a%20%26%201'); respond(req, row('a & 1')); await pending;
  pending = h.api.getFireFloorMap('28F'); await tick(); req = h.requests.at(-1);
  assert.equal(req.url, 'https://fire.test/api/fire/v1/floors/28F/map'); respond(req, null); assert.equal(await pending, null);
});

for (const invalid of ['original-token', 'wrong-origin', 'expired']) test('invalid independent session is blocked: '+invalid, async () => {
  const h = harness(); h.api.setFireSessionProvider(() => ({ ...session(),
    ...(invalid === 'original-token' ? { accessToken: 'original-business-session' } : invalid === 'wrong-origin' ? { origin: 'https://other.test' } : { expiresAt: '2000-01-01T00:00:00Z' }) }));
  await assert.rejects(h.api.getFireNewsList(1), e => e.code === 401); assert.equal(h.requests.length, 0);
});

test('account changes during authorization or response never expose prior content', async () => {
  let resolve; const h = harness(); h.api.setFireSessionProvider(() => new Promise(r => { resolve = r; }));
  let pending = h.api.getFireNewsDetail('a'); h.changeAccount(); resolve(session());
  await assert.rejects(pending, e => e.code === 401); assert.equal(h.requests.length, 0);
  h.api.setFireSessionProvider(session); pending = h.api.getFireNewsDetail('a'); await tick(); h.changeAccount();
  // Simulate a second switch while the request is in flight.
  const req = h.requests.at(-1); respond(req, row('a'));
  await assert.rejects(pending, e => e.code === 401);
});

test('missing pagination cursor is rejected and server error keys are preserved', async () => {
  const h = harness(); h.api.setFireSessionProvider(session);
  let pending = h.api.getFireNewsList(); await tick(); respond(h.requests.at(-1), { items: [row('a')], hasMore: true });
  await assert.rejects(pending, e => e.code === 'FIRE_INVALID_DATA');
  pending = h.api.getFireNewsList('expired'); await tick();
  h.requests.at(-1).success({ statusCode: 422, data: { code: 422, errorKey: 'cursor_expired' } });
  await assert.rejects(pending, e => e.errorKey === 'cursor_expired');
});

test('list carries cursor and restarts snapshot only after cursor expiry', async () => {
  const h = harness(); const calls=[];
  const p = h.page('newsList', { getFireNewsList: async marker => {
    calls.push(marker);
    if(marker === 'next') throw Object.assign(new Error(), { code: 422, errorKey: 'cursor_expired' });
    return { items: [row('a')], hasMore: true, nextCursor: 'next' };
  } });
  await p.reloadNews(); await p.loadMore();
  assert.deepEqual(calls, [1, 'next', 1]); assert.equal(p.data.items.length, 1);
});

test('body and fixed notices refresh expiring image grants and stop timers when hidden', async () => {
  const h = harness(); const expiry = new Date(Date.now()+60000).toISOString();
  const detail = h.page('newsDetail', { getFireNewsDetail: async () => ({ ...row('a'), mediaExpiresAt: expiry }) });
  detail.onLoad({id:'a'}); await detail.loadArticle(); assert.equal(h.timers.size, 1);
  const timer = [...h.timers.values()][0]; assert.ok(timer.ms > 40000 && timer.ms <= 50000);
  detail.onHide(); assert.equal(h.timers.size, 0);
  const home = h.page('home', { getFireNotices: async () => [{ ...row('n'), mediaExpiresAt: expiry }] });
  await home.loadNotices(); assert.equal(h.timers.size, 1); home.onUnload(); assert.equal(h.timers.size, 0);
});

test('expired map is re-queried before preview and current version replaces old image', async () => {
  const h = harness(); let count=0;
  const p = h.page('floorMap', { getFireFloorMap: async floorId => ({ floorId, version: String(++count), imageUrl:'https://fire.test/new.png', expiresAt:new Date(Date.now()+60000).toISOString() }) });
  p.onLoad({floorId:'28F'}); await p.loadMap();
  p.data.map.expiresAt = '2000-01-01T00:00:00Z'; await p.previewMap();
  assert.equal(count, 2); assert.equal(p.data.map.version, '2'); assert.equal(h.requests.at(-1).current, 'https://fire.test/new.png');
  p.onHide(); assert.equal(h.timers.size, 0);
});

test('controlled detail and fixed notice rendering decorates canonical case headings without changing metadata', async () => {
  const h = harness();
  const value = { ...row('case'), content: '<h2>事故经过</h2><p>正文</p>', revision: 7 };
  const detail = h.page('newsDetail', { getFireNewsDetail: async () => value });
  detail.onLoad({ id: 'case' }); await detail.loadArticle();
  assert.match(detail.data.article.content, /<h2 style="/); assert.equal(detail.data.article.revision, 7); assert.equal(value.content, '<h2>事故经过</h2><p>正文</p>');
  const home = h.page('home', { getFireNotices: async () => [value] }); await home.loadNotices();
  assert.match(home.data.notices[0].content, /<h2 style="/); assert.equal(home.data.notices[0].revision, 7);
});
