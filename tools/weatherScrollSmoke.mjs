// Isolated browser layout regression: no live identity, content writes, location, or notifications.
import fs from 'node:fs/promises';
import path from 'node:path';
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';
const require = createRequire(import.meta.url);
const { chromium } = require(process.env.FIRE_PERF_PLAYWRIGHT || 'playwright');
const origin = 'https://127.0.0.1:8766';
const output = process.env.FIRE_SCROLL_OUTPUT;
if (!output) throw new Error('FIRE_SCROLL_OUTPUT must name a new evidence directory');
await fs.mkdir(output);
const report = { isolated: true, writes: 0, checks: [], errors: [], passed: false };
const browser = await chromium.launch({ headless: true, ...(process.env.FIRE_CHROME_EXECUTABLE ? { executablePath: process.env.FIRE_CHROME_EXECUTABLE } : {}) });
const context = await browser.newContext({ ignoreHTTPSErrors: true, locale: 'zh-CN' });
const stamp = new Date().toISOString(), expires = new Date(Date.now() + 3600000).toISOString();
const alerts = Array.from({ length: 40 }, (_, i) => ({ id: String(i).padStart(32, '0'), revision: 1,
  title: '隔离滚动测试预警 ' + String(i + 1).padStart(2, '0'), description: '仅用于验证列表滚动，不是真实天气预警。',
  category: '1025', region: '隔离测试点', source: 'qweather', status: 'active', validFrom: stamp,
  expiresAt: expires, observedAt: stamp, attributions: ['隔离布局测试'] }));
await context.route('**/*', async route => {
  const request = route.request(), url = new URL(request.url());
  if (url.origin !== origin || !['GET', 'HEAD'].includes(request.method())) {
    report.errors.push('Rejected unexpected request');
    return route.abort();
  }
  const prefix = '/api/fire/admin/v1';
  if (!url.pathname.startsWith(prefix)) return route.continue();
  const endpoint = url.pathname.slice(prefix.length);
  const ok = data => route.fulfill({ status: 200, json: { code: 200, data } });
  if (endpoint === '/session') return ok({ subjectId: 'ISOLATED_LAYOUT_TEST', organization: 'isolated-layout', permissions: ['fire.weather.review', 'fire.weather.configure', 'fire.content.edit'], permissionsVersion: 'test', csrfToken: 'isolated-only' });
  if (endpoint === '/integrations') return ok({ identity: 'connected', externalWeather: 'configured', shuguanNotifications: 'not_connected' });
  if (endpoint === '/weather-alerts') return ok({ items: alerts, externalWeather: 'configured', shuguanNotifications: 'not_connected' });
  if (endpoint === '/weather-monitor') return ok({ providerStatus: 'configured', pollSeconds: 300,
    location: { revision: 1, label: '隔离布局测试大厦', latitude: 20, longitude: 110, queryLatitude: 20, queryLongitude: 110, source: 'manual', accuracy: null, locatedAt: null, confirmedBy: 'ISOLATED_LAYOUT_TEST', confirmedAt: stamp },
    observation: { condition: '测试天气', temperature: 25, temperatureUnit: '°C', humidity: 61, windSpeed: 2, windUnit: 'm/s', observedAt: stamp, attributions: ['隔离布局测试来源，仅用于重现完整监测卡片。'] },
    observationStatus: 'stale', observationError: '', alertsStatus: 'error', alertsError: 'weather_invalid_response', alertsCheckedAt: null, lastAttemptAt: stamp });
  report.errors.push('Unexpected API route: ' + endpoint);
  return route.fulfill({ status: 501, json: { code: 501, msg: 'No isolated fixture' } });
});
const page = await context.newPage();
page.on('pageerror', error => report.errors.push(error.message));
try {
  for (const [width, height] of [[1280,593],[1280,420],[1920,890],[960,600],[700,600],[390,844],[390,500]]) {
    await page.setViewportSize({ width, height });
    await page.goto(origin + '/admin/?page=weather');
    await page.getByText(alerts[0].title, { exact: true }).waitFor();
    const before = await page.evaluate(() => {
      const workspace = document.querySelector('.weather-workspace'), panel = document.querySelector('.split-panels');
      return { rootClientHeight: workspace.clientHeight, rootScrollHeight: workspace.scrollHeight,
        overflowY: getComputedStyle(workspace).overflowY, panelHeight: panel.clientHeight,
        documentOverflowX: document.documentElement.scrollWidth > innerWidth + 1 };
    });
    const value = { width, height, before };
    report.checks.push(value);
    await page.screenshot({ path: path.join(output, 'weather-' + width + 'x' + height + '-initial.png') });
    assert.ok(before.panelHeight >= 200, 'List/detail panel collapsed: ' + JSON.stringify(value));
    assert.equal(before.documentOverflowX, false);
    const rootBox = await page.locator('.weather-workspace').boundingBox();
    await page.mouse.move(rootBox.x + rootBox.width - 6, rootBox.y + 24);
    await page.mouse.wheel(0, 3000);
    await page.waitForFunction(() => {
      const panel = document.querySelector('.split-panels').getBoundingClientRect();
      return panel.top < innerHeight - 180 && panel.bottom > 180;
    });
    const table = page.locator('.alert-table-wrap');
    const box = await table.boundingBox();
    const mouseY = (Math.max(0, box.y) + Math.min(height - 24, box.y + box.height)) / 2;
    await page.mouse.move(box.x + Math.min(box.width / 2, 200), mouseY);
    await page.mouse.wheel(0, 10000);
    await page.waitForFunction(() => document.querySelector('.alert-table-wrap').scrollTop > 0);
    const last = page.locator('.el-table__row').filter({ hasText: alerts.at(-1).title });
    const lastBox = await last.boundingBox();
    assert.ok(lastBox && lastBox.y >= 0 && lastBox.y + lastBox.height <= height + 1, 'Last alert not reachable using mouse wheel');
    value.after = await page.evaluate(() => ({ rootScrollTop: document.querySelector('.weather-workspace').scrollTop,
      documentScrollTop: document.scrollingElement.scrollTop, tableScrollTop: document.querySelector('.alert-table-wrap').scrollTop }));
    await last.getByRole('button', { name: '查看并决定', exact: true }).click();
    const detail = page.locator('.alert-detail').filter({ visible: true });
    await detail.getByRole('heading', { name: alerts.at(-1).title, exact: true }).waitFor();
    const detailBox = await detail.boundingBox();
    await page.mouse.move(detailBox.x + detailBox.width / 2, (Math.max(0, detailBox.y) + Math.min(height - 12, detailBox.y + detailBox.height)) / 2);
    await page.mouse.wheel(0, 3000);
    await page.waitForFunction(() => {
      const detail = [...document.querySelectorAll('.alert-detail')].find(item => item.getBoundingClientRect().width > 0);
      const button = [...detail.querySelectorAll('button')].find(item => item.textContent.includes('暂缓处理'));
      const box = button.getBoundingClientRect();
      return box.top >= 0 && box.bottom <= innerHeight;
    });
    value.lastAlertAndDetailReachable = true;
    value.detailActionsReachable = true;
    await page.screenshot({ path: path.join(output, 'weather-' + width + 'x' + height + '-detail.png') });
  }
  assert.deepEqual(report.errors, []);
  report.passed = true;
} catch (error) {
  report.failure = error.message;
  throw error;
} finally {
  await browser.close();
  await fs.writeFile(path.join(output, 'result.json'), JSON.stringify(report, null, 2));
}
console.log(JSON.stringify(report, null, 2));
