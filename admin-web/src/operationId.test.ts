// @vitest-environment jsdom
// @vitest-environment-options {"url":"http://192.0.2.10:5175"}
import { afterEach, expect, it, vi } from 'vitest'
import { createOperationId } from './operationId'

afterEach(() => vi.unstubAllGlobals())

it('creates valid distinct request IDs when randomUUID is unavailable on LAN HTTP', () => {
  vi.stubGlobal('crypto', { getRandomValues: crypto.getRandomValues.bind(crypto) })
  const ids = Array.from({ length: 100 }, () => createOperationId())
  expect(new Set(ids).size).toBe(ids.length)
  for (const id of ids) expect(id).toMatch(/^[a-f0-9]{32}$/)
})
