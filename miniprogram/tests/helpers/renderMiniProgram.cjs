const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const { execFileSync } = require('node:child_process');

const defaultCompilerPath = process.env.WXML_COMPILER || '';
function compilePageWxml(pagePath) {
  if (!defaultCompilerPath || !fs.existsSync(defaultCompilerPath)) throw new Error('Set WXML_COMPILER to the official WeChat compiler');
  const output = execFileSync(defaultCompilerPath, ['-d', pagePath], { cwd: path.resolve(__dirname, '../..'), encoding: 'utf8' });
  const context = { window: {}, console };
  vm.createContext(context);
  vm.runInContext(output, context);
  const render = context.$gwx(pagePath);
  if (typeof render !== 'function') throw new Error('WXML renderer was not generated');
  return data => render(JSON.parse(JSON.stringify(data)), {});
}
function flattenTree(tree) {
  return !tree || typeof tree !== 'object' ? [] : [tree, ...(tree.children || []).flatMap(flattenTree)];
}
module.exports = { defaultCompilerPath, compilePageWxml, flattenTree };
