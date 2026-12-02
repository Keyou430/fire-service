const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const test = require('node:test');
const assert = require('node:assert/strict');
const root = path.resolve(__dirname, '..');
const moduleValue = { exports: {} };
vm.runInNewContext(fs.readFileSync(path.join(root, 'utils/fireDisplay.js'), 'utf8'), { module: moduleValue });
const { decorateFireCaseHtml } = moduleValue.exports;
test('decorates only explicitly controlled canonical headings and lists', () => {
  for (const tag of ['h2','h3','blockquote','ol','ul','li']) assert.match(decorateFireCaseHtml('<'+tag+'>正文</'+tag+'>', true), new RegExp('<'+tag+' style="'));
});
test('external and unknown sources remain byte-for-byte unchanged', () => {
  const html = '<h2 class="x" style="color:blue" onclick="doNotRun()">正文</h2>';
  assert.equal(decorateFireCaseHtml(html), html); assert.equal(decorateFireCaseHtml(html, false), html);
});
test('complex attributes, malformed markup and unsupported elements are left alone', () => {
  for (const html of ['<h2 style="color:blue">正文</h2>', '<h2 title="broken>正文</h2>', '<h2>正文', '<h2x>正文</h2x>', '<script>x</script><h2>正文</h2>']) {
    assert.equal(decorateFireCaseHtml(html, true), html);
  }
});
test('does not rewrite heading-like text inside attributes', () => {
  const html = '<a href="https://example.test" title="<h2>">链接</a><h2>标题</h2>';
  const result = decorateFireCaseHtml(html, true);
  assert.ok(result.includes('title="<h2>"')); assert.ok(result.includes('<h2 style="'));
});
test('preserves text, media URLs and case; enhancement is idempotent', () => {
  const html = '<H2>标题</H2><p>正文</p><img src="/api/fire/media/aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa">';
  const result = decorateFireCaseHtml(html, true);
  assert.ok(result.includes('<H2 style="')); assert.ok(result.endsWith('<p>正文</p><img src="/api/fire/media/aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa">'));
  assert.equal(decorateFireCaseHtml(result, true), result);
});
test('empty and non-target content are unchanged', () => {
  for (const html of ['', '<p>正文 &lt;h2&gt;</p>', null, undefined]) assert.equal(decorateFireCaseHtml(html, true), html);
});

test('browser and mini-program use the same six fixed style rules', () => {
  const browser = fs.readFileSync(path.join(root, '../admin-web/src/preview/caseDecorate.ts'), 'utf8');
  const literal = /export const caseStyles: Record<string, string> = (\{[\s\S]*?\n\})/.exec(browser)[1];
  const rules = vm.runInNewContext('(' + literal + ')');
  for (const tag of Object.keys(rules)) assert.ok(decorateFireCaseHtml('<'+tag+'>正文</'+tag+'>', true).includes('style="'+rules[tag]+'"'));
});
