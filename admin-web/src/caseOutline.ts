import { sanitizePreview } from './preview/sanitize'
export type CaseSection = { label: string; index: number | null; filled: boolean }
const labels = ['事故经过', '隐患剖析', '警示总结']
export function caseOutline(html: string): CaseSection[] {
  const fragment = sanitizePreview(html), headings = [...fragment.querySelectorAll('h2')]
  return labels.map(label => {
    const index = headings.findIndex(heading => (heading.textContent || '').replace(/^(?:[一二三四五六七八九十]+(?:[、.．]|\s+)|[0-9]+[.．])\s*/, '').trim() === label)
    if (index < 0) return { label, index: null, filled: false }
    let node: ChildNode | null = headings[index]!.nextSibling, filled = false
    while (node && !(node instanceof Element && node.tagName === 'H2')) { if (node.textContent?.trim() || node instanceof Element && (node.tagName === 'IMG' || node.querySelector('img'))) filled = true; node = node.nextSibling }
    return { label, index, filled }
  })
}
