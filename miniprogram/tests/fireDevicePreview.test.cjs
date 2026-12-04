const test = require('node:test');
const assert = require('node:assert/strict');
const path = require('node:path');
const root = path.resolve(__dirname, '..');
const invite = 'a'.repeat(24);
function harness({ env = 'develop', platform = 'android', session, response, hold = false } = {}) {
  const store = { token: 'business', ...(session ? { fireDevicePreviewSession: session } : {}) }, requests = [], images = [], videos = [];
  let exchange;
  global.wx = {
    getAccountInfoSync: () => ({ miniProgram: { envVersion: env } }), getDeviceInfo: () => ({ platform }),
    getStorageSync: key => store[key], setStorageSync: (key, value) => { store[key] = value; }, removeStorageSync: key => { delete store[key]; },
    getImageInfo: request => { images.push(request.src); request.success({ path: 'http://tmp/image' }); },
    downloadFile: request => { videos.push(request.url); request.success({ statusCode: 200, tempFilePath: 'http://tmp/video' }); },
    request: request => { requests.push(request); if (request.method === 'POST') { exchange = request; if (!hold) finish(); }
      else request.success({ statusCode: 200, data: { code: 200, data: response || { items: [], hasMore: false, nextCursor: null } } }); }
  };
  const origin = 'http://192.0.2.10:8767';
  function finish(data = { origin, accessToken: 'preview', expiresAt: new Date(Date.now() + 600000).toISOString() }) {
    exchange.success({ statusCode: 200, data: { code: 200, data } });
  }
  for (const name of ['utils/fireApi.js', 'utils/fireDevicePreview.js', 'utils/fireDisplay.js']) delete require.cache[require.resolve(path.join(root, name))];
  const api = require(path.join(root, 'utils/fireApi.js'));
  return { api, store, requests, images, videos, origin, finish };
}
for (const platform of ['android', 'ios']) test(platform + ' preview exchanges separately and waits for initialization', async () => {
  const h = harness({ platform, hold: true });
  h.api.initializeFireDevicePreview({ firePreviewOrigin: h.origin, firePreviewCode: invite });
  const result = h.api.getFireNewsList();
  assert.equal(h.requests.length, 1); assert.equal(h.requests[0].url, h.origin + '/local-device/session');
  assert.deepEqual(h.requests[0].data, { code: invite }); assert.equal(h.requests[0].header.Authorization, undefined);
  h.finish(); await result; assert.equal(h.requests[1].header.Authorization, 'Bearer preview'); assert.equal(h.store.token, 'business');
});
for (const value of [{ origin: 'http://127.0.0.1:8767', code: invite }, { origin: 'http://192.0.2.10:8767/path', code: invite }, { origin: 'http://192.0.2.10:8767', code: '' }, { origin: 'https://192.0.2.10:8767', code: invite }]) test('invalid parameters reject without request ' + JSON.stringify(value), async () => {
  const h = harness(); h.api.initializeFireDevicePreview({ firePreviewOrigin: value.origin, firePreviewCode: value.code });
  await assert.rejects(h.api.getFireNewsList()); assert.equal(h.requests.length, 0);
});
for (const invalid of [{ origin: 'http://192.0.2.11:8767', accessToken: 'preview' }, { accessToken: '' }, { accessToken: 'business' }, { expiresAt: '2000-01-01T00:00:00Z' }]) test('invalid session rejects ' + JSON.stringify(invalid), async () => {
  const h = harness({ hold: true }); h.api.initializeFireDevicePreview({ firePreviewOrigin: h.origin, firePreviewCode: invite });
  h.finish({ origin: h.origin, accessToken: 'preview', expiresAt: new Date(Date.now() + 600000).toISOString(), ...invalid });
  await assert.rejects(h.api.getFireNewsList()); assert.equal(h.requests.length, 1); assert.equal(h.store.token, 'business');
});
for (const env of ['release', 'trial']) test(env + ' ignores saved preview and parameters', async () => {
  const h = harness({ env, session: { origin: 'http://192.0.2.10:8767', accessToken: 'preview', expiresAt: new Date(Date.now()+600000).toISOString() } });
  h.api.initializeFireDevicePreview({ firePreviewOrigin: h.origin, firePreviewCode: invite });
  await assert.rejects(h.api.getFireNewsList()); assert.equal(h.requests.length, 0);
});
test('media cache binds preview origin and feeds article video parser', async () => {
  const origin = 'http://192.0.2.10:8767', image = origin + '/api/fire/files/image', video = origin + '/api/fire/files/video';
  const foreign = 'http://192.0.2.11:8767/api/fire/files/foreign';
  const h = harness({ response: { id: 'a', title: 'a', content: `<img src="${image}"><img src="${foreign}"><video src="${video}"></video><video src="${foreign}"></video>` } });
  h.api.initializeFireDevicePreview({ firePreviewOrigin: origin, firePreviewCode: invite });
  const article = await h.api.getFireNewsDetail('a');
  assert.deepEqual(h.images, [image]); assert.deepEqual(h.videos, [video]); assert.match(article.content, /http:\/\/tmp\/image/);
  const blocks = require(path.join(root, 'utils/fireDisplay.js')).splitFireArticle(article.content);
  assert.equal(blocks.find(b => b.type === 'video').src, video); assert.equal(h.api.resolveFireVideoSource(video), 'http://tmp/video');
  assert.equal(blocks.filter(b => b.type === 'video').length, 1);
});
test('business token changes while authorization is pending block requests', async () => {
  const h = harness({ hold: true }); h.api.initializeFireDevicePreview({ firePreviewOrigin: h.origin, firePreviewCode: invite });
  const pending = h.api.getFireNewsList(); h.store.token = 'changed'; h.finish(); await assert.rejects(pending); assert.equal(h.requests.length, 1);
});

function storedSession(overrides = {}) {
  return { origin: 'http://192.0.2.10:8767', accessToken: 'saved-preview', inviteCode: invite, expiresAt: new Date(Date.now() + 600000).toISOString(), ...overrides };
}
test('valid cached session is reused on repeated entry without exchanging the one-time code', async () => {
  const session = storedSession(), h = harness({ session });
  await h.api.initializeFireDevicePreview({ firePreviewOrigin: h.origin, firePreviewCode: invite });
  await h.api.getFireNewsList();
  assert.equal(h.requests.length, 1); assert.equal(h.requests[0].method, 'GET');
  assert.equal(h.requests[0].header.Authorization, 'Bearer saved-preview');
  assert.equal(h.store.fireDevicePreviewSession, session); assert.equal(h.store.token, 'business');
});
for (const [label, session] of [
  ['expired', storedSession({ expiresAt: '2000-01-01T00:00:00Z' })],
  ['different origin', storedSession({ origin: 'http://192.0.2.11:8767' })],
  ['business token', storedSession({ accessToken: 'business' })],
  ['empty token', storedSession({ accessToken: '' })]
]) test(label + ' cached session requires a fresh exchange and fails closed if it fails', async () => {
  const h = harness({ session, hold: true });
  h.api.initializeFireDevicePreview({ firePreviewOrigin: h.origin, firePreviewCode: invite });
  assert.equal(h.requests.length, 1); assert.equal(h.requests[0].method, 'POST');
  assert.equal(h.store.fireDevicePreviewSession, undefined);
  h.requests[0].fail({});
  await assert.rejects(h.api.getFireNewsList());
  assert.equal(h.requests.length, 1); assert.equal(h.store.token, 'business');
});
for (const code of ['', 'x', 'a'.repeat(23), 'a'.repeat(129), 'a'.repeat(23) + '!', 'a'.repeat(23) + '\n']) {
  test('invalid invitation is rejected even with valid cached session: ' + JSON.stringify(code), async () => {
    const h = harness({ session: storedSession() });
    h.api.initializeFireDevicePreview({ firePreviewOrigin: h.origin, firePreviewCode: code });
    await assert.rejects(h.api.getFireNewsList()); assert.equal(h.requests.length, 0);
    assert.equal(h.store.fireDevicePreviewSession, undefined);
  });
}
test('invitation accepts upper limit and URL-safe characters', async () => {
  const h = harness({ hold: true }), code = 'a'.repeat(126) + '_-';
  h.api.initializeFireDevicePreview({ firePreviewOrigin: h.origin, firePreviewCode: code });
  assert.equal(h.requests[0].data.code, code); h.finish(); await h.api.getFireNewsList();
});

for (const encoded of [false, true]) test('8768 preview origin ' + (encoded ? 'encoded once' : 'as provided') + ' exchanges and reuses the session', async () => {
  const origin = 'http://192.0.2.10:8768', h = harness({ hold: true });
  const options = { firePreviewOrigin: encoded ? encodeURIComponent(origin) : origin, firePreviewCode: invite };
  h.api.initializeFireDevicePreview(options);
  assert.equal(h.requests[0].url, origin + '/local-device/session');
  h.finish({ origin, accessToken: 'preview-8768', expiresAt: new Date(Date.now() + 600000).toISOString() });
  await h.api.getFireNewsList();
  assert.equal(h.requests[1].url, origin + '/api/fire/v1/news');
  await h.api.initializeFireDevicePreview(options);
  await h.api.getFireNewsList();
  assert.equal(h.requests.length, 3); assert.equal(h.requests[2].method, 'GET');
});
for (const origin of ['http%3A%2F%2F192.0.2.10%3A8768%', encodeURIComponent(encodeURIComponent('http://192.0.2.10:8768')), 'a'.repeat(129)]) {
  test('malformed, double-encoded or oversized origin is rejected: ' + origin, async () => {
    const h = harness({ session: storedSession() });
    h.api.initializeFireDevicePreview({ firePreviewOrigin: origin, firePreviewCode: invite });
    await assert.rejects(h.api.getFireNewsList()); assert.equal(h.requests.length, 0);
    assert.equal(h.store.fireDevicePreviewSession, undefined);
  });
}


test('consumed invitation stays a preview authorization error after WeChat login, not another login prompt', async () => {
  const h = harness({ hold: true });
  await h.api.initializeFireDevicePreview({ firePreviewOrigin: h.origin, firePreviewCode: 'bad' });
  // A fresh valid invitation rejected by the reader represents a consumed or expired code.
  const initializing = h.api.initializeFireDevicePreview({ firePreviewOrigin: h.origin, firePreviewCode: invite });
  h.requests[0].success({ statusCode: 401, data: { code: 401, errorKey: 'device_preview_invite_expired' } });
  await initializing;
  const display = require(path.join(root, 'utils/fireDisplay.js'));
  for (const token of ['business', 'new-business-session']) {
    h.store.token = token;
    await assert.rejects(h.api.getFireNewsList(), error => {
      assert.equal(error.code, 'FIRE_PREVIEW_AUTH_REQUIRED');
      const state = display.getFireErrorState(error);
      assert.equal(state.status, 'preview'); assert.match(state.message, /重新.*扫码/);
      return true;
    });
  }
  assert.equal(h.requests.length, 1);
});
test('expired saved preview authorization does not request WeChat login', async () => {
  const h = harness({ session: storedSession({ expiresAt: '2000-01-01T00:00:00Z' }) });
  await assert.rejects(h.api.getFireNewsList(), error => error.code === 'FIRE_PREVIEW_AUTH_REQUIRED');
  assert.equal(h.requests.length, 0); assert.equal(h.store.token, 'business');
});
test('reader rejection of a cached preview session retains request ID but not the login state', async () => {
  const h = harness({ session: storedSession() });
  const requestId = 'a'.repeat(32);
  global.wx.request = request => {
    h.requests.push(request);
    request.success({ statusCode: 401, header: { 'X-Request-Id': requestId },
      data: { code: 'ERR_LOGIN', errorKey: 'device_preview_session_invalid', msg: 'rescan' } });
  };
  await assert.rejects(h.api.getFireNewsList(), error => {
    assert.equal(error.code, 'FIRE_PREVIEW_AUTH_REQUIRED');
    assert.equal(error.requestId, requestId);
    assert.equal(require(path.join(root, 'utils/fireDisplay.js')).getFireErrorState(error).status, 'preview');
    return true;
  });
  assert.equal(h.requests.length, 1); assert.equal(h.store.token, 'business');
});

test('a fresh invitation recovers failed preview authorization without business login', async () => {
  const h = harness({ hold: true });
  let initialized = h.api.initializeFireDevicePreview({ firePreviewOrigin: h.origin, firePreviewCode: invite });
  h.requests[0].success({ statusCode: 401, data: { code: 401 } }); await initialized;
  await assert.rejects(h.api.getFireNewsList(), error => error.code === 'FIRE_PREVIEW_AUTH_REQUIRED');
  initialized = h.api.initializeFireDevicePreview({ firePreviewOrigin: h.origin, firePreviewCode: 'b'.repeat(24) });
  h.finish(); await initialized;
  const list = await h.api.getFireNewsList(); assert.deepEqual(list.items, []);
  assert.equal(h.requests.length, 3); assert.equal(h.store.token, 'business');
  assert.equal(require(path.join(root, 'utils/fireLog.js')).getFireLogs().some(entry => entry.code === 'FIRE_PREVIEW_AUTH_REQUIRED'), true);
});
test('preview network failures remain retryable errors instead of login or rescan authorization errors', async () => {
  const h = harness({ hold: true });
  const initialized = h.api.initializeFireDevicePreview({ firePreviewOrigin: h.origin, firePreviewCode: invite });
  h.requests[0].fail({}); await initialized;
  await assert.rejects(h.api.getFireNewsList(), error => {
    assert.equal(error.code, 'FIRE_NETWORK_ERROR');
    assert.equal(require(path.join(root, 'utils/fireDisplay.js')).getFireErrorState(error).status, 'error');
    return true;
  });
});


for (const previousInvite of [undefined, 'b'.repeat(24)]) {
  test('fresh QR replaces ' + (previousInvite ? 'a different invitation session' : 'a legacy cached session') + ' after reader restart', async () => {
    const h = harness({ session: storedSession({ inviteCode: previousInvite }), hold: true });
    const options = { firePreviewOrigin: h.origin, firePreviewCode: invite };
    const initializing = h.api.initializeFireDevicePreview(options);
    assert.equal(h.requests.length, 1);
    assert.equal(h.requests[0].method, 'POST');
    assert.deepEqual(h.requests[0].data, { code: invite });
    assert.equal(h.store.fireDevicePreviewSession, undefined);
    h.finish();
    await initializing;
    await h.api.getFireNewsList();
    assert.equal(h.requests[1].header.Authorization, 'Bearer preview');
    await h.api.initializeFireDevicePreview(options);
    await h.api.getFireNewsList();
    assert.equal(h.requests.filter(request => request.method === 'POST').length, 1);
    assert.equal(h.requests.length, 3);
    assert.equal(h.store.token, 'business');
  });
}
test('failed replacement QR exchange cannot reuse the previous cached session', async () => {
  const h = harness({ session: storedSession({ inviteCode: 'b'.repeat(24) }), hold: true });
  const initializing = h.api.initializeFireDevicePreview({ firePreviewOrigin: h.origin, firePreviewCode: invite });
  assert.equal(h.requests.length, 1);
  h.requests[0].success({ statusCode: 401, data: { code: 401 } });
  await initializing;
  await assert.rejects(h.api.getFireNewsList(), error => error.code === 'FIRE_PREVIEW_AUTH_REQUIRED');
  assert.equal(h.store.fireDevicePreviewSession, undefined);
  assert.equal(h.requests.length, 1);
  assert.equal(h.store.token, 'business');
});
