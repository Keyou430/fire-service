// @vitest-environment jsdom
import { afterEach, describe, expect, it } from 'vitest'
import { moveNavigation, orderNavigation, readNavigationOrder } from './navigation'
const items = [{ key: 'content', label: '资讯' }, { key: 'weather', label: '天气' }, { key: 'floor', label: '图纸' }]
afterEach(() => localStorage.clear())
describe('account-local top navigation order', () => {
  it('filters unknown, duplicate and revoked entries without granting access', () => { expect(orderNavigation(items.slice(0, 2), ['floor', 'unknown', 'weather', 'weather']).map(item => item.key)).toEqual(['weather', 'content']) })
  it('moves by stable IDs and does not mutate input data', () => { const order = ['content', 'weather', 'floor']; expect(moveNavigation(items, order, 'content', 'floor')).toEqual(['weather', 'content', 'floor']); expect(order).toEqual(['content', 'weather', 'floor']); expect(moveNavigation(items, order, 'content', null)).toEqual(['weather', 'floor', 'content']) })
  it('ignores invalid or same-item drop targets', () => { for (const [key, target] of [['content','content'],['unknown','weather'],['content','unknown']]) expect(moveNavigation(items, [], key!, target!)).toEqual(items.map(item => item.key)) })
  it('isolates users and ignores malformed or unsupported preferences', () => { localStorage.setItem('alice', JSON.stringify({ version: 1, order: ['weather','content'] })); expect(readNavigationOrder('alice', items)).toEqual(['weather','content','floor']); expect(readNavigationOrder('bob', items)).toEqual(['content','weather','floor']); for (const value of ['{','null','{"version":2,"order":["weather"]}','{"version":1,"order":false}']) { localStorage.setItem('broken',value); expect(readNavigationOrder('broken',items)).toEqual(['content','weather','floor']) } })
  it('drops non-string entries while retaining newly authorized items', () => { localStorage.setItem('layout', JSON.stringify({ version: 1, order: [null, 3, 'weather', {}, 'weather'] })); expect(readNavigationOrder('layout', items)).toEqual(['weather','content','floor']) })
})
