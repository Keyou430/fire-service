import type { ArticleInput } from './api'

export type NewDraftCopy = { creationId: string; form: ArticleInput }
const creationIdPattern = /^[0-9a-f]{32}$/

// 每篇未确认的新稿单独占一个键，同一标签页中另一篇保存失败也不会覆盖它。
export function readNewDraftCopies(scope: string): NewDraftCopy[] {
  const copies: NewDraftCopy[] = []
  const prefix = scope + ':'
  for (let index = 0; index < sessionStorage.length; index++) {
    const key = sessionStorage.key(index)
    if (!key?.startsWith(prefix)) continue
    const creationId = key.slice(prefix.length)
    if (!creationIdPattern.test(creationId)) continue
    try {
      const form = JSON.parse(sessionStorage.getItem(key) || 'null')
      if (form && typeof form.title === 'string' && typeof form.content === 'string' &&
          typeof form.summary === 'string' && (form.kind === 'news' || form.kind === 'notice')) {
        copies.push({ creationId, form: { title: form.title, summary: form.summary, content: form.content, kind: form.kind } })
      }
    } catch { /* 单个损坏的副本不影响其他草稿。 */ }
  }
  return copies
}
