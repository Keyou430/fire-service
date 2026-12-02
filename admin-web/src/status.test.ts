import { describe, expect, it } from 'vitest'
import { statusTone } from './status'
describe('business status tones', () => {
  it.each(['published','fresh','connected','accepted','recent'])('only marks confirmed %s positive', value => expect(statusTone(value)).toBe('success'))
  it.each(['failed','error','invalid_config'])('marks %s as failure', value => expect(statusTone(value)).toBe('danger'))
  it.each(['unknown','stale','not_connected','new-provider-state'])('keeps %s visibly uncertain', value => expect(statusTone(value)).toBe('warning'))
  it.each(['draft','cancelled','not_started','disabled'])('keeps neutral %s neutral', value => expect(statusTone(value)).toBe('info'))
})
