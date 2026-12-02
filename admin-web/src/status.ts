export type StatusTone = 'success' | 'warning' | 'danger' | 'info'
const positive = new Set(['published', 'fresh', 'connected', 'accepted', 'recent', 'current', 'succeeded', 'delivered', 'success'])
const failure = new Set(['failed', 'error', 'invalid_config', 'rejected'])
const neutral = new Set(['draft', 'cancelled', 'not_started', 'disabled'])
export function statusTone(status: string): StatusTone { return positive.has(status) ? 'success' : failure.has(status) ? 'danger' : neutral.has(status) ? 'info' : 'warning' }
