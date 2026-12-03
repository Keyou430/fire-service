export type NavigationItem = { key: string; label: string }
export function orderNavigation(items: NavigationItem[], order: string[]): NavigationItem[] {
  const byKey = new Map(items.map(item => [item.key, item]))
  return [...new Set([...order, ...items.map(item => item.key)])].flatMap(key => byKey.has(key) ? [byKey.get(key)!] : [])
}
export function moveNavigation(items: NavigationItem[], order: string[], key: string, before: string | null): string[] {
  const ordered = orderNavigation(items, order).map(item => item.key)
  if (!ordered.includes(key) || before === key || before !== null && !ordered.includes(before)) return ordered
  const next = ordered.filter(value => value !== key)
  next.splice(before === null ? next.length : next.indexOf(before), 0, key)
  return next
}
export function readNavigationOrder(storageKey: string, items: NavigationItem[]): string[] {
  try {
    const value = JSON.parse(localStorage.getItem(storageKey) || 'null')
    if (value?.version === 1 && Array.isArray(value.order)) return orderNavigation(items, value.order.filter((key: unknown) => typeof key === 'string').slice(0, 100)).map(item => item.key)
  } catch { /* Preferences never block navigation. */ }
  return items.map(item => item.key)
}
