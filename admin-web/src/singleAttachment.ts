import { Extension } from '@tiptap/vue-3'
import type { Node } from '@tiptap/pm/model'
import { Plugin, PluginKey } from '@tiptap/pm/state'

export const attachmentLimitMessage = '正文最多一个附件，图片和视频二选一；请先删除已有附件'
export const loadArticleContent = new PluginKey('loadArticleContent')

export function attachmentCount(doc: Node) {
  let count = 0
  doc.descendants(node => { if (node.type.name === 'image' || node.type.name === 'video') count++ })
  return count
}

export function singleAttachment(onReject: () => void) {
  return Extension.create({
    name: 'singleAttachment',
    addProseMirrorPlugins() {
      return [new Plugin({
        filterTransaction(transaction, state) {
          if (!transaction.docChanged || transaction.getMeta(loadArticleContent)) return true
          const before = attachmentCount(state.doc), after = attachmentCount(transaction.doc)
          // 在事务层拦截新增附件；历史内容可整理或删减，但不能继续增加，保存仍须减到一个。
          if (after <= 1 || after <= before) return true
          onReject()
          return false
        },
      })]
    },
  })
}
