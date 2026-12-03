const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const test = require('node:test');
const assert = require('node:assert/strict');
const { execFileSync } = require('node:child_process');
const root = path.resolve(__dirname, '..');

function loadApi(config, requests) {
  const module = { exports: {} };
  vm.runInNewContext(fs.readFileSync(path.join(root, 'utils/fireApi.js'), 'utf8'), {
    module, require: name => name.endsWith('fireLog.js') ? { writeFireLog() {} } : ({ Config: config }),
    wx: { getStorageSync: () => 'business-token', request: options => requests.push(options) },
  });
  return module.exports;
}

function page(api) {
  let definition;
  let token = 'first-account';
  vm.runInNewContext(fs.readFileSync(path.join(root, 'packageFire/pages/home/home.js'), 'utf8'), {
    Page: value => { definition = value; },
    wx: { getStorageSync: () => token },
    require: modulePath => modulePath.endsWith('/fireApi.js') ? api : require(path.join(root, 'packageFire/pages/home', modulePath)),
  });
  const instance = { ...definition, data: structuredClone(definition.data), setData(value) { Object.assign(this.data, value); } };
  return { instance, changeAccount: () => { token = 'second-account'; } };
}

test('notices stay independent when daily news is absent or fails', async () => {
  const { instance } = page({ getDailyFireNews: async () => { throw { code: 503 }; }, getFireNotices: async () => [{ id: 'n1', title: '人离断电', content: '<p>下班断电</p>' }] });
  await Promise.all([instance.loadDailyNews(), instance.loadNotices()]);
  assert.equal(instance.data.status, 'error');
  assert.equal(instance.data.noticesStatus, 'ready');
  assert.equal(instance.data.notices[0].title, '人离断电');
});

test('late fixed notice response cannot cross accounts or hidden pages', async () => {
  let resolve;
  const { instance, changeAccount } = page({ getFireNotices: () => new Promise(value => { resolve = value; }) });
  const pending = instance.loadNotices();
  changeAccount(); instance.onHide();
  resolve([{ id: 'secret', title: '旧账号', content: '旧账号内容' }]);
  await pending;
  assert.equal(instance.data.notices.length, 0);
});

test('reserved and partially configured independent endpoints never send business credentials', async () => {
  const requests = [];
  const empty = loadApi({ baseURL: 'https://old.test', fire: {} }, requests);
  await assert.rejects(empty.getFireNotices(), error => error.code === 'FIRE_NOT_CONFIGURED');
  const partial = loadApi({ baseURL: 'https://old.test', fire: { baseURL: 'https://fire.test', notices: '/api/fire/v1/notices' } }, requests);
  await assert.rejects(partial.getFireNotices(), error => error.code === 'FIRE_NOT_CONFIGURED');
  assert.equal(requests.length, 0);
});

const compiler = process.env.WXML_COMPILER;
test('native WXML compiler accepts all four fire pages including fixed notices', { skip: !compiler || !fs.existsSync(compiler) }, () => {
  for (const name of ['home', 'newsList', 'newsDetail', 'floorMap']) {
    execFileSync(compiler, ['-d', 'packageFire/pages/' + name + '/' + name + '.wxml'], { cwd: root, encoding: 'utf8' });
  }
});
