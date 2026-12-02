<script setup lang="ts">
import DisabledHint from './common/DisabledHint.vue'
import { ElButton, ElMessageBox } from 'element-plus'
import { onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { EditorContent, useEditor, Node as TiptapNode, mergeAttributes } from '@tiptap/vue-3'
import StarterKit from '@tiptap/starter-kit'
import Image from '@tiptap/extension-image'
import { caseTemplate } from '../caseTemplate'
import { api, type MediaView } from '../api'

const props = defineProps<{ modelValue: string; resetKey?: number; disabled?: boolean; disabledReason?: string; maxImageBytes?: number }>()
const emit = defineEmits<{ error: [message: string]; preview: [html: string]; change: []; 'cursor-section': [index: number] }>()
let previewTimer: ReturnType<typeof setTimeout> | undefined, maximumTimer: ReturnType<typeof setTimeout> | undefined
let lastLength = props.modelValue.length
function clearPreview() { clearTimeout(previewTimer); clearTimeout(maximumTimer); previewTimer = maximumTimer = undefined }
function emitPreview() { clearPreview(); const html = editor.value?.getHTML() ?? props.modelValue; lastLength = html.length; emit('preview', html) }
function schedulePreview() { clearTimeout(previewTimer); previewTimer = setTimeout(emitPreview, Math.max(lastLength, editor.value?.state.doc.content.size || 0) > 50_000 ? 600 : 250); maximumTimer ??= setTimeout(emitPreview, 1000) }
function cursorSection() { const instance = editor.value; if (!instance) return; let ordinal = -1, current = -1; instance.state.doc.descendants((node, position) => { if (node.type.name === 'heading' && node.attrs.level === 2) { ordinal++; if (position <= instance.state.selection.from) current = ordinal } }); emit('cursor-section', current) }
function focusSection(index: number) { let ordinal = -1; editor.value?.state.doc.descendants((node, position) => { if (node.type.name === 'heading' && node.attrs.level === 2 && ++ordinal === index) editor.value?.chain().focus().setTextSelection(position + 1).scrollIntoView().run() }) }
async function insertCase() { const instance = editor.value, key = props.resetKey; if (!instance || props.disabled) return; if (!instance.isEmpty) { try { await ElMessageBox.confirm('在光标处插入案例结构模板？', '插入案例结构') } catch { return } } if (!props.disabled && editor.value === instance && props.resetKey === key) instance.chain().focus().insertContent(caseTemplate).run() }
onMounted(emitPreview)
onBeforeUnmount(clearPreview)
const changed = ref(false), uploading = ref(false), linking = ref(false)
const Video = TiptapNode.create({
  name: 'video', group: 'block', atom: true, draggable: true,
  addAttributes() { return { src: { default: null } } },
  parseHTML() { return [{ tag: 'video[src]' }] },
  renderHTML({ HTMLAttributes }) { return ['video', mergeAttributes(HTMLAttributes, { controls: '', preload: 'metadata', playsinline: '' })] },
})
const editor = useEditor({
  content: props.modelValue, editable: !props.disabled,
  extensions: [StarterKit.configure({ heading: { levels: [2, 3] }, link: { openOnClick: false, protocols: ['https'] } }), Image, Video],
  onUpdate: ({ transaction }) => { if (transaction.docChanged) { changed.value = true; emit('change'); schedulePreview(); cursorSection() } },
  onSelectionUpdate: cursorSection,
  editorProps: { attributes: { 'aria-label': '资讯正文', role: 'textbox', 'aria-multiline': 'true' } },
})
watch(() => [props.modelValue, props.resetKey] as const, ([value]) => { clearPreview(); editor.value?.commands.setContent(value, { emitUpdate: false }); changed.value = false; lastLength = value.length; emit('preview', value); emit('cursor-section', -1) })
// Serialize once when saving; typing must not rerender the parent article list.
defineExpose({ getContent: () => editor.value?.getHTML() ?? props.modelValue, hasChanges: () => changed.value, isUploading: () => uploading.value, focusSection, insertCase })
watch(() => props.disabled, value => editor.value?.setEditable(!value, false))

async function link() {
  const instance = editor.value, key = props.resetKey
  if (!instance || props.disabled || linking.value) return
  const selection = { from: instance.state.selection.from, to: instance.state.selection.to }, selectedDocument = instance.state.doc
  linking.value = true
  try {
    const { value } = await ElMessageBox.prompt('请输入HTTPS链接；留空可移除当前链接', '编辑链接', {
      inputValue: instance.getAttributes('link').href || '', inputPlaceholder: 'https://',
      confirmButtonText: '确定', cancelButtonText: '取消', closeOnClickModal: false,
      inputValidator: value => {
        if (!value.trim()) return true
        try { if (new URL(value.trim()).protocol === 'https:') return true } catch {}
        return '链接必须是有效的HTTPS地址'
      },
    })
    if (props.disabled || instance.isDestroyed || editor.value !== instance || props.resetKey !== key || instance.state.doc !== selectedDocument) return
    const chain = instance.chain().focus().setTextSelection(selection).extendMarkRange('link'), href = value.trim()
    if (href) chain.setLink({ href: new URL(href).href }).run()
    else chain.unsetLink().run()
  } catch (error) {
    if (error !== 'cancel' && error !== 'close') emit('error', error instanceof Error ? error.message : '链接编辑失败')
  } finally { linking.value = false }
}

async function upload(event: Event, kind: 'image' | 'video' = 'image') {
  const element = event.target as HTMLInputElement
  const file = element.files?.[0]
  if (!file) return
  const instance = editor.value, key = props.resetKey, video = kind === 'video'
  if (props.disabled || uploading.value || !instance) return
  const limit = video ? 50 * 1024 * 1024 : props.maxImageBytes || 10 * 1024 * 1024
  if (file.size > limit) { emit('error', (video ? '视频' : '图片') + '不能超过' + limit / (1024 * 1024) + 'MiB'); element.value = ''; return }
  if (video && !/\.mp4$/i.test(file.name)) { emit('error', '请选择MP4视频（H.264/AAC）'); element.value = ''; return }
  const data = new FormData(); data.append('file', file); uploading.value = true
  try {
    const item = await api<MediaView>(video ? '/article-videos' : '/article-media', { method: 'POST', body: data })
    if (props.disabled || editor.value !== instance || props.resetKey !== key) return
    if (video) instance.chain().focus().insertContent({ type: 'video', attrs: { src: item.previewUrl } }).run()
    else instance.chain().focus().setImage({ src: item.previewUrl }).run()
  }
  catch (error) { emit('error', (error as Error).message) }
  finally { element.value = ''; uploading.value = false }
}
</script>

<template>
  <section class="body-editor">
    <div class="editor-toolbar" role="toolbar" aria-label="正文格式">
      <slot name="actions" />
      <DisabledHint :reason="(disabled) ? (disabledReason || '当前正文不可编辑，请先进入草稿编辑态') : ''"><el-button text :disabled="disabled" :class="{ 'is-active': editor?.isActive('paragraph') }" :aria-pressed="!!editor?.isActive('paragraph')" @click="editor?.chain().focus().setParagraph().run()">正文</el-button></DisabledHint>
      <DisabledHint v-for="level in [2,3] as const" :key="level" :reason="(disabled) ? (disabledReason || '当前正文不可编辑，请先进入草稿编辑态') : ''"><el-button text :disabled="disabled" :class="{ 'is-active': editor?.isActive('heading', { level }) }" :aria-pressed="!!editor?.isActive('heading', { level })" @click="editor?.chain().focus().toggleHeading({ level }).run()">H{{ level }}</el-button></DisabledHint>
      <DisabledHint :reason="(disabled) ? (disabledReason || '当前正文不可编辑，请先进入草稿编辑态') : ''"><el-button text :disabled="disabled" :class="{ 'is-active': editor?.isActive('bold') }" :aria-pressed="!!editor?.isActive('bold')" @click="editor?.chain().focus().toggleBold().run()">加粗</el-button></DisabledHint>
      <DisabledHint :reason="(disabled) ? (disabledReason || '当前正文不可编辑，请先进入草稿编辑态') : ''"><el-button text :disabled="disabled" :class="{ 'is-active': editor?.isActive('bulletList') }" :aria-pressed="!!editor?.isActive('bulletList')" @click="editor?.chain().focus().toggleBulletList().run()">无序列表</el-button></DisabledHint>
      <DisabledHint :reason="(disabled) ? (disabledReason || '当前正文不可编辑，请先进入草稿编辑态') : ''"><el-button text :disabled="disabled" :class="{ 'is-active': editor?.isActive('orderedList') }" :aria-pressed="!!editor?.isActive('orderedList')" @click="editor?.chain().focus().toggleOrderedList().run()">有序列表</el-button></DisabledHint>
      <DisabledHint :reason="(disabled) ? (disabledReason || '当前正文不可编辑，请先进入草稿编辑态') : ''"><el-button text :disabled="disabled" :class="{ 'is-active': editor?.isActive('blockquote') }" :aria-pressed="!!editor?.isActive('blockquote')" @click="editor?.chain().focus().toggleBlockquote().run()">引用</el-button></DisabledHint>
      <DisabledHint :reason="disabled ? (disabledReason || '当前正文不可编辑，请先进入草稿编辑态') : linking ? '请先完成或取消链接编辑' : ''"><el-button text :disabled="disabled || linking" @click="link">链接</el-button></DisabledHint>
      <DisabledHint help="按事故经过、隐患剖析、警示总结组织正文" :reason="(disabled) ? (disabledReason || '当前正文不可编辑，请先进入草稿编辑态') : ''"><el-button text :disabled="disabled" @click="insertCase">插入案例结构</el-button></DisabledHint>
      <DisabledHint :reason="(disabled || uploading) ? (uploading ? '图片正在上传并校验，请等待完成' : disabledReason || '当前正文不可编辑，请先进入草稿编辑态') : ''"><label class="upload-label">{{ uploading ? '上传校验中…' : '上传图片' }}<input aria-label="上传正文图片" type="file" accept="image/png,image/jpeg" :disabled="disabled || uploading" @change="upload($event)"></label></DisabledHint>
      <DisabledHint help="MP4：H.264视频、可选AAC音频，50MiB以内、最长30分钟" :reason="disabled || uploading ? (uploading ? '媒体正在上传校验，请稍候' : disabledReason || '当前正文不可编辑') : ''"><label class="upload-label">{{ uploading ? '上传校验中…' : '上传视频' }}<input aria-label="上传正文视频" type="file" accept="video/mp4,.mp4" :disabled="disabled || uploading" @change="upload($event, 'video')"></label></DisabledHint>
    </div>
    <EditorContent :editor="editor" class="editor-document" />
  </section>
</template>

<style scoped>.editor-document{flex:1;min-height:0;overflow:hidden}</style>
