import DOMPurify from 'dompurify'
const tags = ['p', 'br', 'h2', 'h3', 'strong', 'b', 'em', 'i', 'ul', 'ol', 'li', 'blockquote', 'a', 'img', 'video']
const media = /^\/api\/fire\/(?:admin\/v1\/article-media|media)\/[a-f0-9]{32}$/
export function isPermanentImage(src: string) {
  const prefix = 'https://media.wygzc.cn/com/test/perm/'
  if (!src.startsWith(prefix) || src.length > 2048 || /[\s\\?#"'<>]/.test(src)) return false
  try {
    return src.slice(prefix.length).split('/').map(decodeURIComponent)
      .every(part => !!part && part !== '.' && part !== '..' && !/[\\/]/.test(part))
  } catch { return false }
}
function isPreviewMedia(src: string) {
  if (media.test(src)) return true
  // 仅发送权限看到的是服务端签发的同源临时文件地址。
  return isFileGrant(src)
}
export function isFileGrant(src: string) {
  return src.startsWith(location.origin + '/') && /^\/api\/fire\/files\/[A-Za-z0-9_-]{43}$/.test(src.slice(location.origin.length))
}
// Gray uploads use a different, verified media host; keep this opt-in.
const grayMedia = /^https:\/\/upstream\.example\.invalid\/com\/fire\/img\/[a-zA-Z0-9_-]+\.(?:png|jpe?g)(?:\?[^#\\\s]*)?$/i
export function sanitizePreview(html: string, grayPublication = false): DocumentFragment {
  const fragment = DOMPurify.sanitize(html, { ALLOWED_TAGS: tags, ALLOWED_ATTR: ['href', 'title', 'src', 'alt'], ALLOW_DATA_ATTR: false, ALLOW_ARIA_ATTR: false, FORBID_TAGS: ['script', 'style', 'iframe', 'object', 'embed', 'svg', 'math', 'template'], FORBID_CONTENTS: ['script', 'style', 'iframe', 'object', 'embed', 'svg', 'math', 'template'], RETURN_DOM_FRAGMENT: true })
  for (const element of fragment.querySelectorAll('*')) {
    const allowed = element.tagName === 'A' ? ['href', 'title'] : element.tagName === 'IMG' ? ['src', 'alt', 'title'] : element.tagName === 'VIDEO' ? ['src'] : []
    for (const attr of [...element.attributes]) if (!allowed.includes(attr.name)) element.removeAttribute(attr.name)
    if (element.tagName === 'A') {
      const href = element.getAttribute('href') || ''
      try { if (new URL(href).protocol !== 'https:') element.removeAttribute('href') } catch { element.removeAttribute('href') }
      if (element.hasAttribute('href')) element.setAttribute('target', '_blank')
      element.setAttribute('rel', 'noopener noreferrer')
    }
    if (element.tagName === 'VIDEO') {
      if (!isPreviewMedia(element.getAttribute('src') || '')) { element.remove(); continue }
      element.setAttribute('controls', ''); element.setAttribute('preload', 'metadata'); element.setAttribute('playsinline', '')
    }
    if (element.tagName === 'IMG') {
      const src = element.getAttribute('src') || ''
      if (!isPreviewMedia(src) && !isPermanentImage(src) && !(grayPublication && grayMedia.test(src))) element.remove()
    }
  }
  return fragment
}
