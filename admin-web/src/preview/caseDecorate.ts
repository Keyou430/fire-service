export const caseStyles: Record<string, string> = {
  h2: 'display:block;margin:28px 0 12px;padding-left:10px;border-left:3px solid #A63D2F;font-size:17px;line-height:1.5;font-weight:600;color:#273448;',
  h3: 'display:block;margin:20px 0 8px;font-size:15px;line-height:1.6;font-weight:600;color:#273448;',
  blockquote: 'display:block;margin:12px 0;padding:10px 14px;background:#FBF1E4;border-left:3px solid #9A5714;',
  ol: 'margin:8px 0 8px 22px;padding:0;', ul: 'margin:8px 0 8px 22px;padding:0;', li: 'margin:6px 0;line-height:1.9;',
}
// Only call on the DOM fragment returned by sanitizePreview; input attributes are never copied.
export function decorateCaseFragment(fragment: DocumentFragment): DocumentFragment {
  for (const element of fragment.querySelectorAll('h2,h3,blockquote,ol,ul,li')) element.setAttribute('style', caseStyles[element.tagName.toLowerCase()] || '')
  return fragment
}
