const assert = require('node:assert/strict');
const test = require('node:test');
const { getFireErrorState, buildFireStateCard } = require('../utils/fireDisplay.js');

test('missing employee authorization shows an actionable service message instead of empty content', () => {
  const error = { code: 503, errorKey: 'employee_reader_unconfigured', message: 'private-response' };
  const state = getFireErrorState(error);
  const card = buildFireStateCard(error);
  assert.equal(state.status, 'error');
  assert.match(state.message, /员工授权.*配置/);
  assert.match(card.title, /授权/);
  assert.match(card.summary, /配置/);
  assert.doesNotMatch(JSON.stringify({ state, card }), /private|内容准备中|暂无已发布/);
});

test('unmapped employees retain the permission boundary and see the association problem', () => {
  const state = getFireErrorState({ code: 403, errorKey: 'employee_unmapped' });
  assert.equal(state.status, 'forbidden');
  assert.match(state.message, /关联.*消防/);
  assert.match(buildFireStateCard({ code: 403, errorKey: 'employee_unmapped' }).summary, /关联/);
});

test('ordinary login and network failures keep their original behavior', () => {
  assert.equal(getFireErrorState({ code: 401 }).status, 'login');
  assert.equal(getFireErrorState({ code: 'FIRE_NETWORK_ERROR' }).status, 'error');
  assert.equal(buildFireStateCard({ code: 401 }).summary, '点击进入消防专区');
});
