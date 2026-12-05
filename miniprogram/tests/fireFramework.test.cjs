const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const assert = require('node:assert/strict');
const { test } = require('node:test');

const root = path.resolve(__dirname, '..');
const read = file => fs.readFileSync(path.join(root, file.startsWith('pages/') ? 'host-fragments/' + file : file), 'utf8');
const sourceWithoutImports = file => read(file).replace(/import\s*\{[\s\S]*?\}\s*from\s*['"][^'"]+['"];?/g, '');
const article = (id = 'article-1') => ({ id, title: '测试资讯', summary: '受控测试摘要', publishedAt: '2026-11-23T09:00:00+08:00' });
const mapData = floorId => ({ floorId, imageUrl: 'https://media.example.invalid/' + floorId + '.png', version: 'test-version' });

function harness(options = {}) {
  let token = options.token === undefined ? 'test-token' : options.token;
  let config = options.config || { baseURL: 'https://api.example.invalid', fire: {} };
  let stack = options.stack || [];
  const calls = [];
  const requests = [];
  const wx = {
    getStorageSync: key => key === 'token' ? token : '',
    request: request => { requests.push(request); if (options.request) options.request(request); },
    navigateTo: value => calls.push(['navigateTo', value]),
    redirectTo: value => calls.push(['redirectTo', value]),
    navigateBack: value => calls.push(['navigateBack', value]),
    switchTab: value => calls.push(['switchTab', value]),
    previewImage: value => calls.push(['previewImage', value]),
    showToast: value => calls.push(['showToast', value])
  };
  const modules = {};
  function load(file) {
    if (modules[file]) return modules[file];
    const module = { exports: {} };
    vm.runInNewContext(read(file), { module, wx, Date, getCurrentPages: () => stack,
      require: name => name.endsWith('fireLog.js') ? { writeFireLog() {} } : ({ Config: config }) }, { filename: file });
    modules[file] = module.exports;
    return module.exports;
  }
  const api = options.api || load('utils/fireApi.js');
  if (!options.api) api.setFireSessionProvider(({origin}) => ({ origin, accessToken: 'verified-fire-session', expiresAt: new Date(Date.now() + 600000).toISOString() }));
  const navigation = load('utils/fireNavigation.js');
  const display = load('utils/fireDisplay.js');
  function page(file, params = {}) {
    let result;
    vm.runInNewContext(sourceWithoutImports(file), {
      Page: value => { result = value; }, wx, Date, console, setTimeout, clearTimeout,
      getCurrentPages: () => stack,
      require: modulePath => {
        if (modulePath.endsWith('/config.js')) return { Config: config };
        if (modulePath.endsWith('/fireApi.js')) return api;
        if (modulePath.endsWith('/fireNavigation.js')) return navigation;
        if (modulePath.endsWith('/fireDisplay.js')) return display;
        if (modulePath.endsWith('/flexibleOfficeRanking.js')) return load('utils/flexibleOfficeRanking.js');
        throw new Error('Unexpected module: ' + modulePath);
      }
    }, { filename: file });
    result.data = JSON.parse(JSON.stringify(result.data));
    result.setData = function(value, callback) { this.data = { ...this.data, ...value }; if (callback) callback(); };
    if (result.onLoad && !file.includes('/index/')) result.onLoad(params);
    return result;
  }
  return { api, navigation, display, page, calls, requests,
    setToken: value => { token = value; }, setConfig: value => { config = value; }, setStack: value => { stack = value; } };
}

function deferred() {
  let resolve;
  let reject;
  const promise = new Promise((yes, no) => { resolve = yes; reject = no; });
  return { promise, resolve, reject };
}

function fireError(code) { const error = new Error('Controlled test failure'); error.code = code; return error; }

test('reserved endpoints make no requests, including before login', async () => {
  const h = harness({ token: '' });
  const queries = [h.api.getDailyFireNews('2026-11-23'), h.api.getFireNewsList(1),
    h.api.getFireNewsDetail('article-1'), h.api.getFireFloorMap('28F')];
  for (const query of queries) await assert.rejects(query, error => error.code === 'FIRE_NOT_CONFIGURED');
  assert.equal(h.requests.length, 0);
});

test('queries use only the independent API and verified bearer and preserve authentication and permission errors', async () => {
  let response = { statusCode: 200, data: { code: 200, data: { businessDate: '2026-11-23', article: article() } } };
  const h = harness({ config: { baseURL: 'https://api.example.invalid', fire: { baseURL: 'https://api.example.invalid' } },
    request: request => request.success(response) });
  await h.api.getDailyFireNews('2026-11-23');
  assert.equal(h.requests[0].url, 'https://api.example.invalid/api/fire/v1/daily-news');
  assert.equal(h.requests[0].method, 'GET');
  assert.equal(h.requests[0].data.date, '2026-11-23');
  assert.equal(h.requests[0].header.Authorization, 'Bearer verified-fire-session'); assert.equal(h.requests[0].header.token, undefined);
  h.setToken('new-token');
  h.setConfig({ baseURL: 'https://next.example.invalid', fire: { baseURL: 'https://next.example.invalid' } });
  await h.api.getDailyFireNews('2026-11-23');
  assert.equal(h.requests[1].url, 'https://next.example.invalid/api/fire/v1/daily-news');
  assert.equal(h.requests[1].header.Authorization, 'Bearer verified-fire-session'); assert.equal(h.requests[1].header.token, undefined);
  for (const code of [401, 403]) {
    response = { statusCode: code, data: { code, msg: '受控拒绝' } };
    await assert.rejects(h.api.getDailyFireNews('2026-11-23'), error => error.code === code);
  }
  response = { statusCode: 200, data: { code: 'ERR_LOGIN', msg: '登录已失效' } };
  await assert.rejects(h.api.getDailyFireNews('2026-11-23'), error => error.code === 401);
  h.setToken('');
  const before = h.requests.length;
  await assert.rejects(h.api.getDailyFireNews('2026-11-23'), error => error.code === 401);
  assert.equal(h.requests.length, before);
});

test('invalid endpoint configuration and mismatched article or floor results are rejected', async () => {
  const h = harness({ config: { baseURL: 'https://api.example.invalid', fire: { baseURL: 'https://other.example.invalid/daily' } } });
  await assert.rejects(h.api.getDailyFireNews('2026-11-23'), error => error.code === 'FIRE_INVALID_CONFIG');
  assert.equal(h.requests.length, 0);
  const badArticle = harness({ config: { baseURL: 'https://api.example.invalid', fire: { baseURL: 'https://api.example.invalid' } },
    request: request => request.success({ statusCode: 200, data: { code: 200, data: { ...article('wrong-id'), content: '<p>test</p>' } } }) });
  await assert.rejects(badArticle.api.getFireNewsDetail('article-1'), error => error.code === 'FIRE_INVALID_DATA');
  const badMap = harness({ config: { baseURL: 'https://api.example.invalid', fire: { baseURL: 'https://api.example.invalid' } },
    request: request => request.success({ statusCode: 200, data: { code: 200, data: mapData('7F') } }) });
  await assert.rejects(badMap.api.getFireFloorMap('28F'), error => error.code === 'FIRE_INVALID_DATA');
});

test('daily cards use Shanghai dates and preserve the real publication date for older content', () => {
  const { display } = harness();
  assert.equal(display.getFireBusinessDate(Date.parse('2026-12-31T16:00:00Z')), '2027-01-01');
  assert.equal(display.getFireBusinessDate(Date.parse('2026-11-23T15:59:59Z')), '2026-11-23');
  const old = display.buildDailyFireCard({ businessDate: '2026-11-24', article: article() });
  assert.equal(old.label, '最新消防资讯');
  assert.equal(old.date, '2026-11-23');
  const scheduled = display.buildDailyFireCard({ businessDate: '2026-11-24', article: { ...article(), displayDate: '2026-11-24' } });
  assert.equal(scheduled.label, '今日消防资讯');
  assert.equal(scheduled.date, '2026-11-23');
  assert.equal(display.buildDailyFireCard({ article: null }).articleId, '');
});

test('fire navigation accepts fixed targets and encodes article identifiers without arbitrary redirects', () => {
  const { navigation: n } = harness();
  assert.equal(n.buildFirePath('https://other.example.invalid'), n.FIRE_HOME_PATH);
  assert.equal(n.buildFirePath('fireFloorMap', 'unknown'), n.FIRE_HOME_PATH);
  assert.equal(n.buildFireLoginPath('fireNewsDetail', ''), '/pages/login/login?redirect=fireHome');
  assert.equal(n.buildFirePath('fireNewsDetail', 'id&redirect=other'), '/packageFire/pages/newsDetail/newsDetail?id=id%26redirect%3Dother');
  assert.equal(n.buildFireLoginPath('fireNewsList'), '/pages/login/login?redirect=fireNewsList');
  assert.equal(n.buildFireLoginPath('fireFloorMap', '6F_STORAGE'), '/pages/login/login?redirect=fireFloorMap&floorId=6F_STORAGE');
});

test('all four framework pages open in the pending state without requests when endpoints are not configured', async () => {
  const h = harness();
  const home = h.page('packageFire/pages/home/home.js');
  const list = h.page('packageFire/pages/newsList/newsList.js');
  const detail = h.page('packageFire/pages/newsDetail/newsDetail.js', { id: 'article-1' });
  const map = h.page('packageFire/pages/floorMap/floorMap.js', { floorId: '28F' });
  await Promise.all([home.loadDailyNews(), list.reloadNews(), detail.loadArticle(), map.loadMap()]);
  for (const page of [home, list, detail, map]) assert.equal(page.data.status, 'pending');
  assert.equal(home.data.floors.length, 3);
  assert.equal(h.requests.length, 0);
  const index = h.page('pages/index/index.js');
  await index.onShow();
  assert.equal(index.data.fireCard.title, '消防服务尚未接入');
  assert.match(home.data.message, /服务地址/);
  h.setConfig({ fire: { baseURL: 'https://fire.example.test' } });
  h.api.setFireSessionProvider(null);
  await home.loadDailyNews();
  assert.match(home.data.message, /员工授权/);
  assert.equal(h.requests.length, 0);
  index.openFireHome();
  assert.equal(h.calls.at(-1)[1].url, h.navigation.FIRE_HOME_PATH);
});

test('pagination prevents simultaneous loads, deduplicates rows, and retains rows when loading more fails', async () => {
  let next = deferred();
  const pages = [];
  const h = harness({ api: { getFireNewsList: page => {
    pages.push(page);
    return page === 1 ? Promise.resolve({ items: [article('a')], hasMore: true }) : next.promise;
  } } });
  const page = h.page('packageFire/pages/newsList/newsList.js');
  await page.reloadNews();
  const second = page.loadMore();
  page.loadMore();
  assert.deepEqual(pages, [1, 2]);
  next.reject(fireError('FIRE_NETWORK_ERROR'));
  await second;
  assert.deepEqual(Array.from(page.data.items, item => item.id), ['a']);
  assert.equal(page.data.status, 'ready');
  assert.ok(page.data.loadMoreError);
  next = deferred();
  const retry = page.loadMore();
  next.resolve({ items: [article('a'), article('b')], hasMore: false });
  await retry;
  assert.deepEqual(Array.from(page.data.items, item => item.id), ['a', 'b']);
  assert.equal(page.data.hasMore, false);
});

test('daily queries ignore a late response after the page hides or the account changes', async () => {
  const pending = deferred();
  const h = harness({ api: { getDailyFireNews: () => pending.promise } });
  const page = h.page('packageFire/pages/home/home.js');
  const loading = page.loadDailyNews();
  page.onHide();
  h.setToken('different-account');
  pending.resolve({ businessDate: '2026-11-23', article: article() });
  await loading;
  assert.equal(page.data.news.articleId, '');
});

test('rapid floor switching never displays another floor and stale image errors are ignored', async () => {
  const first = deferred();
  const second = deferred();
  const h = harness({ api: { getFireFloorMap: id => id === '28F' ? first.promise : second.promise } });
  const page = h.page('packageFire/pages/floorMap/floorMap.js', { floorId: '28F' });
  const loading = page.loadMap();
  page.selectFloor({ currentTarget: { dataset: { id: '7F' } } });
  second.resolve(mapData('7F'));
  await new Promise(resolve => setImmediate(resolve));
  first.resolve(mapData('28F'));
  await loading;
  assert.equal(page.data.map.floorId, '7F');
  page.handleImageError({ currentTarget: { dataset: { url: mapData('28F').imageUrl } } });
  assert.equal(page.data.imageFailed, false);
  page.previewMap();
  assert.equal(h.calls.at(-1)[1].current, mapData('7F').imageUrl);
  page.handleImageError({ currentTarget: { dataset: { url: mapData('7F').imageUrl } } });
  assert.equal(page.data.imageFailed, true);
});

test('invalid floor identifiers do not request or silently select a different floor', async () => {
  const h = harness();
  const page = h.page('packageFire/pages/floorMap/floorMap.js', { floorId: 'unknown' });
  await page.loadMap();
  assert.equal(page.data.status, 'missing');
  assert.equal(page.data.map, null);
  assert.equal(h.requests.length, 0);
});

test('authentication failures clear content and detail login preserves the target identifier', async () => {
  const h = harness({ api: { getFireNewsDetail: () => Promise.reject(fireError(401)) } });
  const page = h.page('packageFire/pages/newsDetail/newsDetail.js', { id: 'article & 1' });
  await page.loadArticle();
  assert.equal(page.data.status, 'login');
  assert.equal(page.data.article, null);
  page.login();
  assert.equal(h.calls.at(-1)[1].url, '/pages/login/login?redirect=fireNewsDetail&articleId=article%20%26%201');
});

test('login cold entry and warm return support all fixed fire targets', () => {
  const cases = [
    [{ redirect: 'fireHome' }, '/packageFire/pages/home/home'],
    [{ redirect: 'fireNewsList' }, '/packageFire/pages/newsList/newsList'],
    [{ redirect: 'fireNewsList', keyword: '消防安全' }, '/packageFire/pages/newsList/newsList?keyword=' + encodeURIComponent('消防安全')],
    [{ redirect: 'fireNewsDetail', articleId: 'article-1' }, '/packageFire/pages/newsDetail/newsDetail?id=article-1'],
    [{ redirect: 'fireFloorMap', floorId: '7F' }, '/packageFire/pages/floorMap/floorMap?floorId=7F']
  ];
  for (const [params, url] of cases) {
    const h = harness({ stack: [{ route: 'pages/login/login' }] });
    const page = h.page('pages/login/login.js', params);
    page.finishLogin();
    assert.equal(h.calls[0][1].url, url);
    h.setStack([{ route: url.split('?')[0].slice(1), options: { id: params.articleId, floorId: params.floorId, keyword: params.keyword } }, { route: 'pages/login/login' }]);
    page.finishLogin();
    assert.equal(h.calls.at(-1)[0], 'navigateBack');
  }
});

test('returning to the fire zone reuses its existing stack entry', () => {
  const h = harness({ stack: [{ route: 'packageFire/pages/home/home' }, { route: 'packageFire/pages/newsList/newsList' }, { route: 'packageFire/pages/newsDetail/newsDetail' }] });
  h.navigation.goFireHome();
  assert.equal(h.calls[0][0], 'navigateBack');
  assert.equal(h.calls[0][1].delta, 2);
  h.setStack([{ route: 'packageFire/pages/newsDetail/newsDetail' }]);
  h.navigation.goFireHome();
  assert.equal(h.calls.at(-1)[1].url, h.navigation.FIRE_HOME_PATH);
});


test('preview authorization failures show rescan guidance on every fire screen instead of a login button', async () => {
  const rejectPreview = () => Promise.reject(fireError('FIRE_PREVIEW_AUTH_REQUIRED'));
  const h = harness({ api: { getDailyFireNews: rejectPreview, getFireNotices: rejectPreview,
    getFireNewsList: rejectPreview, getFireNewsDetail: rejectPreview, getFireFloorMap: rejectPreview } });
  const home = h.page('packageFire/pages/home/home.js');
  const list = h.page('packageFire/pages/newsList/newsList.js');
  const detail = h.page('packageFire/pages/newsDetail/newsDetail.js', { id: 'article-1' });
  const map = h.page('packageFire/pages/floorMap/floorMap.js', { floorId: '28F' });
  await Promise.all([home.loadDailyNews(), home.loadNotices(), list.reloadNews(), detail.loadArticle(), map.loadMap()]);
  for (const page of [home, list, detail, map]) {
    assert.equal(page.data.status, 'preview'); assert.match(page.data.message, /重新.*扫码/);
  }
  assert.equal(home.data.noticesStatus, 'preview');
  assert.match(home.data.noticesMessage, /重新.*扫码/);
  assert.equal(home.data.news.title, '需要重新扫码预览');
  assert.equal(h.calls.filter(call => ['navigateTo', 'redirectTo'].includes(call[0])).length, 0);
  for (const name of ['newsList', 'newsDetail', 'floorMap']) {
    const template = read('packageFire/pages/' + name + '/' + name + '.wxml');
    assert.match(template, /status === 'preview'/);
    assert.match(template, /wx:if="{{status === 'login'}}"/);
  }
  const index = h.page('pages/index/index.js');
  await index.loadFireCard(); assert.equal(index.data.fireCard.title, '需要重新扫码预览');
});
test('real business authentication and permission errors retain their original login and forbidden states', () => {
  const h = harness();
  assert.equal(h.display.getFireErrorState(fireError(401)).status, 'login');
  assert.equal(h.display.getFireErrorState(fireError(403)).status, 'forbidden');
});

const { defaultCompilerPath: previewCompiler, compilePageWxml: compilePreviewPage, flattenTree: previewNodes } = require('./helpers/renderMiniProgram.cjs');
test('native WXML rendering hides preview login buttons and retains actual login buttons', { skip: !previewCompiler || !fs.existsSync(previewCompiler) }, () => {
  const h = harness();
  const state = h.display.getFireErrorState(fireError('FIRE_PREVIEW_AUTH_REQUIRED'));
  for (const name of ['home', 'newsList', 'newsDetail', 'floorMap']) {
    const page = h.page('packageFire/pages/' + name + '/' + name + '.js', { id: 'article-1', floorId: '28F' });
    const render = compilePreviewPage('packageFire/pages/' + name + '/' + name + '.wxml');
    const data = { ...page.data, ...state, noticesStatus: 'preview', noticesMessage: state.message,
      news: h.display.buildFireStateCard(fireError('FIRE_PREVIEW_AUTH_REQUIRED')) };
    const tree = render(data);
    assert.match(JSON.stringify(tree), /需要重新扫码预览/);
    const loginButton = node => node.tag === 'wx-button' && /登录(?:查看|阅读)/.test(JSON.stringify(node));
    assert.equal(previewNodes(tree).some(loginButton), false);
    assert.equal(previewNodes(render({ ...data, status: 'login', noticesStatus: 'login' })).some(loginButton), true);
  }
});

test('preview packaging excludes local test evidence and documentation without removing fire pages', () => {
  const config = JSON.parse(read('host-fragments/project.pack-options.json'));
  const ignoredFolders = config.packOptions.ignore.filter(item => item.type === 'folder').map(item => item.value);
  for (const folder of ['.test-runs', 'docs', 'tests', 'fire-service']) assert.equal(ignoredFolders.includes(folder), true);
  assert.equal(ignoredFolders.includes('packageFire'), false);
  assert.equal(ignoredFolders.includes('utils'), false);
});


test('home preview entry initializes authorization before loading its content', async () => {
  const events = [];
  const options = { firePreviewOrigin: 'http://192.0.2.10:8768', firePreviewCode: 'a'.repeat(24) };
  const h = harness({ api: {
    initializeFireDevicePreview(value) { events.push(['preview', value]); },
    getDailyFireNews() { events.push(['daily']); return Promise.resolve({ businessDate: '2026-12-04', article: article() }); },
    getFireNotices() { events.push(['notices']); return Promise.resolve([]); }
  } });
  const home = h.page('packageFire/pages/home/home.js', options);
  await Promise.all([home.loadDailyNews(), home.loadNotices()]);
  assert.equal(events[0][0], 'preview');
  assert.equal(events[0][1], options);
  assert.equal(home.data.status, 'ready');
});
test('home normal entry does not initialize preview authorization', () => {
  let initializations = 0;
  const h = harness({ api: { initializeFireDevicePreview() { initializations++; } } });
  h.page('packageFire/pages/home/home.js');
  assert.equal(initializations, 0);
});
