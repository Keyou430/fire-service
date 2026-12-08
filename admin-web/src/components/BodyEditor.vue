<script setup lang="ts">
import DisabledHint from './common/DisabledHint.vue'
import { ElButton, ElMessageBox } from 'element-plus'
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { EditorContent, useEditor, Node as TiptapNode, mergeAttributes } from '@tiptap/vue-3'
import StarterKit from '@tiptap/starter-kit'
import Image from '@tiptap/extension-image'
import { TextSelection } from '@tiptap/pm/state'
import { caseTemplate } from '../caseTemplate'
import { isFileGrant, isPermanentImage } from '../preview/sanitize'
import { api, type MediaView } from '../api'
import { attachmentCount, attachmentLimitMessage, loadArticleContent, singleAttachment } from '../singleAttachment'

const props = defineProps<{ modelValue: string; resetKey?: number; articleId?: string; disabled?: boolean; disabledReason?: string; maxImageBytes?: number; refreshImageSession?: () => Promise<void>; resolveImage?: (source: string) => Promise<string>; resolveVideo?: (source: string) => Promise<string> }>()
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
const changed = ref(false), uploading = ref(false), linking = ref(false), attachments = ref(0)
const failedImage = ref<HTMLImageElement | null>(null)
const checkingImage = ref(false), imageSessionError = ref('')
let uploadedImage: { path: string; file: File; objectUrl?: string } | undefined
const localDisplays = new Set<HTMLImageElement>()
const serverDisplays = new Set<HTMLImageElement>()
// 编辑区与预览区各有图片节点；分别记录失败，不能让一处成功清掉另一处的重试入口。
const pendingImages = new Map<HTMLImageElement, symbol>()
const failedImages = new Map<HTMLImageElement, string>()
let attemptedImages = new WeakSet<HTMLImageElement>()
const usingLocalImage = ref(false)
function clearLocalDisplays() {
  for (const img of localDisplays) img.removeAttribute('srcset')
  localDisplays.clear()
  usingLocalImage.value = false
}
function updateImageFailure(img?: HTMLImageElement, message = '') {
  if (img) failedImages.set(img, message)
  for (const node of failedImages.keys()) if (!node.isConnected) failedImages.delete(node)
  const latest = [...failedImages.entries()].at(-1)
  failedImage.value = latest?.[0] ?? null
  imageSessionError.value = latest?.[1] ?? ''
}
function clearImageRecovery() {
  for (const img of serverDisplays) img.removeAttribute('srcset')
  serverDisplays.clear()
  attemptedImages = new WeakSet()
  pendingImages.clear(); failedImages.clear()
  failedImage.value = null; imageSessionError.value = ''; checkingImage.value = false
}
function forgetImage() {
  clearLocalDisplays()
  clearImageRecovery()
  if (uploadedImage?.objectUrl) URL.revokeObjectURL(uploadedImage.objectUrl)
  uploadedImage = undefined
  failedImage.value = null
  imageSessionError.value = ''
  checkingImage.value = false
}
async function loadServerImage(img: HTMLImageElement, source: string, generation: number | undefined) {
  const articleId = props.articleId, ticket = Symbol()
  const unchanged = () => generation === props.resetKey && articleId === props.articleId && img.isConnected && img.getAttribute('src') === source
  pendingImages.set(img, ticket)
  checkingImage.value = true; imageSessionError.value = ''
  try {
    const url = await props.resolveImage!(source)
    if (!unchanged()) return
    if (!isFileGrant(url)) throw new Error('图片备用地址无效，请重新打开文章后重试')
    // srcset 只替换当前显示，不把短时凭据写进编辑器或保存的正文。
    img.srcset = url
    serverDisplays.add(img)
  } catch (error) {
    if (unchanged()) updateImageFailure(img, (error as Error).message)
  } finally {
    if (pendingImages.get(img) === ticket) pendingImages.delete(img)
    if (generation === props.resetKey && articleId === props.articleId) checkingImage.value = pendingImages.size > 0
  }
}
function imageResult(event: Event) {
  const img = event.target
  if (!(img instanceof HTMLImageElement)) return
  if (event.type === 'load') {
    if (!localDisplays.has(img)) { failedImages.delete(img); updateImageFailure() }
    return
  }
  updateImageFailure(img)
  const source = img.getAttribute('src')
  if (!uploadedImage || source !== uploadedImage.path || !URL.createObjectURL) {
    if (source && props.resolveImage && !attemptedImages.has(img)) {
      attemptedImages.add(img)
      void loadServerImage(img, source, props.resetKey)
    }
    return
  }
  if (img.srcset) return
  // srcset 只供浏览器临时显示。编辑器保存的 src 始终指向服务器已接受的附件。
  uploadedImage.objectUrl ??= URL.createObjectURL(uploadedImage.file)
  for (const previous of localDisplays) if (!previous.isConnected) localDisplays.delete(previous)
  localDisplays.add(img)
  img.srcset = uploadedImage.objectUrl
  usingLocalImage.value = true
}
async function retryImage() {
  const img = failedImage.value, src = img?.getAttribute('src'), generation = props.resetKey, articleId = props.articleId
  if (!img?.isConnected || !src || checkingImage.value) return
  checkingImage.value = true; imageSessionError.value = ''
  try {
    if (props.resolveImage && !localDisplays.has(img)) {
      await loadServerImage(img, src, generation)
      return
    }
    if (!isPermanentImage(src) && props.refreshImageSession) await props.refreshImageSession()
    // 身份核验期间可能已切换文章，只重载原节点。
    if (generation !== props.resetKey || articleId !== props.articleId || !img.isConnected || img.getAttribute('src') !== src) return
    clearLocalDisplays()
    img.setAttribute('src', src)
  } catch (error) {
    if (generation !== props.resetKey || articleId !== props.articleId || !img.isConnected) return
    const failure = error as { status?: number; errorKey?: string; message?: string }
    updateImageFailure(img, failure.status === 401 || failure.errorKey === 'login_required'
      ? '登录已失效。请在新标签页从数管登录同一账号和单位，再返回重新加载图片。'
      : failure.message || '图片读取身份核验失败，请稍后重试。')
  } finally { if (generation === props.resetKey && articleId === props.articleId) checkingImage.value = pendingImages.size > 0 }
}
watch(attachments, count => { if (!count) forgetImage() })
onBeforeUnmount(forgetImage)
const failedVideo = ref<HTMLVideoElement | null>(null), videoError = ref(''), checkingVideo = ref(false)
let videoSources = new WeakMap<HTMLVideoElement, string>(), attemptedVideos = new WeakSet<HTMLVideoElement>()
const videoDisplays = new Set<HTMLVideoElement>(), failedVideos = new Map<HTMLVideoElement, string>(), pendingVideos = new Map<HTMLVideoElement, symbol>()
function updateVideoFailure(video?: HTMLVideoElement, message = '') {
  if (video) failedVideos.set(video, message)
  for (const node of failedVideos.keys()) if (!node.isConnected) failedVideos.delete(node)
  const latest = [...failedVideos.entries()].at(-1)
  failedVideo.value = latest?.[0] ?? null; videoError.value = latest?.[1] ?? ''
}
function clearVideoRecovery() {
  for (const video of videoDisplays) { const source = videoSources.get(video); if (source) video.setAttribute('src', source) }
  videoDisplays.clear(); failedVideos.clear(); pendingVideos.clear()
  videoSources = new WeakMap(); attemptedVideos = new WeakSet()
  failedVideo.value = null; videoError.value = ''; checkingVideo.value = false
}
async function loadVideo(video: HTMLVideoElement) {
  const source = videoSources.get(video) || video.getAttribute('src'), generation = props.resetKey, articleId = props.articleId, ticket = Symbol()
  if (!source || !props.resolveVideo) return
  videoSources.set(video, source); pendingVideos.set(video, ticket); checkingVideo.value = true
  const unchanged = () => generation === props.resetKey && articleId === props.articleId && video.isConnected && videoSources.get(video) === source
  try {
    const url = await props.resolveVideo(source)
    if (!unchanged()) return
    if (!isFileGrant(url)) throw new Error('视频播放地址无效，请重新打开文章后重试')
    videoDisplays.add(video)
    video.setAttribute('src', url); video.load()
  } catch (error) {
    if (unchanged()) updateVideoFailure(video, (error as Error).message)
  } finally {
    if (pendingVideos.get(video) === ticket) pendingVideos.delete(video)
    if (generation === props.resetKey && articleId === props.articleId) checkingVideo.value = pendingVideos.size > 0
  }
}
function videoResult(event: Event) {
  const video = event.target
  if (!(video instanceof HTMLVideoElement)) return
  if (event.type === 'loadedmetadata') { failedVideos.delete(video); updateVideoFailure(); return }
  updateVideoFailure(video, '视频读取或解码失败，请重新加载；仍无画面时请确认视频为H.264、8位YUV420格式。')
  if (!attemptedVideos.has(video) && props.resolveVideo) { attemptedVideos.add(video); void loadVideo(video) }
}
function mediaError(event: Event) { imageResult(event); videoResult(event) }
function retryVideo() { if (failedVideo.value?.isConnected && !checkingVideo.value) void loadVideo(failedVideo.value) }
watch(attachments, count => { if (!count) clearVideoRecovery() })
onBeforeUnmount(clearVideoRecovery)
const uploadReason = computed(() => props.disabled ? props.disabledReason || '当前正文不可编辑，请先进入草稿编辑态' : uploading.value ? '附件正在上传校验，请稍候' : attachments.value ? attachmentLimitMessage : '')
const Video = TiptapNode.create({
  name: 'video', group: 'block', atom: true, draggable: true,
  addAttributes() { return { src: { default: null } } },
  parseHTML() { return [{ tag: 'video[src]' }] },
  renderHTML({ HTMLAttributes }) { return ['video', mergeAttributes(HTMLAttributes, { controls: '', preload: 'metadata', playsinline: '' })] },
  addNodeView() {
    return ({ node }) => {
      const dom = document.createElement('video')
      dom.controls = true; dom.preload = 'metadata'; dom.playsInline = true
      dom.setAttribute('src', node.attrs.src); videoSources.set(dom, node.attrs.src)
      return { dom, ignoreMutation: () => true, update(next) {
        if (next.type.name !== 'video') return false
        if (videoSources.get(dom) !== next.attrs.src) { dom.setAttribute('src', next.attrs.src); videoSources.set(dom, next.attrs.src) }
        return true
      } }
    }
  },
})
const editor = useEditor({
  content: props.modelValue, editable: !props.disabled,
  extensions: [StarterKit.configure({ heading: { levels: [2, 3] }, link: { openOnClick: false, protocols: ['https'] } }), Image, Video, singleAttachment(() => emit('error', attachmentLimitMessage))],
  onUpdate: ({ transaction }) => { if (transaction.docChanged) { attachments.value = attachmentCount(transaction.doc); changed.value = true; emit('change'); schedulePreview(); cursorSection() } },
  onSelectionUpdate: cursorSection,
  editorProps: { attributes: { 'aria-label': '资讯正文', role: 'textbox', 'aria-multiline': 'true' } },
})
watch(editor, instance => { attachments.value = instance ? attachmentCount(instance.state.doc) : 0 }, { flush: 'sync' })
watch(() => [props.modelValue, props.resetKey, props.articleId] as const, ([value, , articleId], [, , previousArticleId]) => {
  clearPreview()
  clearVideoRecovery()
  const instance = editor.value
  instance?.chain().setMeta(loadArticleContent, true).setContent(value, { emitUpdate: false }).run()
  attachments.value = instance ? attachmentCount(instance.state.doc) : 0
  // 同篇文章保存或首次创建成功时保留本机预览；切换文章必须清理，即使引用相同媒体。
  const path = uploadedImage?.path
  let stillReferenced = false
  if (path) instance?.state.doc.descendants(node => {
    if (node.type.name === 'image' && node.attrs.src === path) stillReferenced = true
  })
  if (stillReferenced && (!previousArticleId || previousArticleId === articleId)) { clearLocalDisplays(); clearImageRecovery() }
  else forgetImage()
  changed.value = false; lastLength = value.length; emit('preview', value); emit('cursor-section', -1)
})
// Serialize once when saving; typing must not rerender the parent article list.
defineExpose({ getContent: () => editor.value?.getHTML() ?? props.modelValue, hasChanges: () => changed.value, isUploading: () => uploading.value, focusSection, insertCase, imageResult, videoResult, mediaError })
watch(() => props.disabled, value => editor.value?.setEditable(!value, false))

async function link() {
  const instance = editor.value, key = props.resetKey
  if (!instance || props.disabled || linking.value) return
  const { selection, doc: selectedDocument } = instance.state
  if (!(selection instanceof TextSelection) || !selection.$from.parent.inlineContent || !selection.$to.parent.inlineContent) {
    emit('error', '请先把光标放在正文文字中，或选中要添加链接的文字')
    return
  }
  const originalHref = instance.getAttributes('link').href || ''
  linking.value = true
  try {
    const { value } = await ElMessageBox.prompt('请输入HTTPS链接；留空可移除当前链接', '编辑链接', {
      inputValue: originalHref, inputPlaceholder: 'https://',
      confirmButtonText: '确定', cancelButtonText: '取消', closeOnClickModal: false,
      inputValidator: value => {
        if (!value.trim()) return true
        try { if (new URL(value.trim()).protocol === 'https:') return true } catch {}
        return '链接必须是有效的HTTPS地址'
      },
    })
    if (props.disabled || instance.isDestroyed || editor.value !== instance || props.resetKey !== key || instance.state.doc !== selectedDocument) return
    const chain = instance.chain().focus().setTextSelection(selection).extendMarkRange('link'), href = value.trim()
    if (!href) chain.unsetLink().run()
    else if (selection.empty && !originalHref) {
      const url = new URL(href).href
      chain.insertContent({ type: 'text', text: url, marks: [{ type: 'link', attrs: { href: url } }] }).run()
    } else chain.setLink({ href: new URL(href).href }).run()
  } catch (error) {
    if (error !== 'cancel' && error !== 'close') emit('error', error instanceof Error ? error.message : '链接编辑失败')
  } finally { linking.value = false }
}

async function upload(event: Event, kind: 'image' | 'video' = 'image') {
  const element = event.target as HTMLInputElement
  const file = element.files?.[0]
  if (!file) return
  const instance = editor.value, key = props.resetKey, video = kind === 'video'
  if (props.disabled || uploading.value || !instance) { element.value = ''; return }
  if (element.files?.length !== 1 || attachmentCount(instance.state.doc)) { emit('error', attachmentLimitMessage); element.value = ''; return }
  const limit = video ? 50 * 1024 * 1024 : props.maxImageBytes || 10 * 1024 * 1024
  if (file.size > limit) { emit('error', (video ? '视频' : '图片') + '不能超过' + limit / (1024 * 1024) + 'MiB'); element.value = ''; return }
  if (video && !/\.mp4$/i.test(file.name)) { emit('error', '请选择MP4视频（H.264/AAC）'); element.value = ''; return }
  const data = new FormData(); data.append('file', file); uploading.value = true
  try {
    const item = await api<MediaView>(video ? '/article-videos' : '/article-media', { method: 'POST', body: data })
    if (props.disabled || instance.isDestroyed || editor.value !== instance || props.resetKey !== key) return
    // 上传期间用户仍可编辑；返回后再次检查，不能覆盖或追加到后来粘贴的附件上。
    if (attachmentCount(instance.state.doc)) { emit('error', attachmentLimitMessage); return }
    if (video) instance.chain().focus().insertContent({ type: 'video', attrs: { src: item.previewUrl } }).run()
    else {
      forgetImage()
      uploadedImage = { path: item.previewUrl, file }
      instance.chain().focus().setImage({ src: item.previewUrl }).run()
    }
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
      <DisabledHint help="正文最多一个附件，图片和视频二选一" :reason="uploadReason"><label class="upload-label" :class="{ 'is-disabled': !!uploadReason }">{{ uploading ? '上传校验中…' : '上传图片' }}<input aria-label="上传正文图片" type="file" accept="image/png,image/jpeg" :disabled="!!uploadReason" @change="upload($event)"></label></DisabledHint>
      <DisabledHint help="正文最多一个附件；MP4：H.264视频、可选AAC音频，50MiB以内、最长30分钟" :reason="uploadReason"><label class="upload-label" :class="{ 'is-disabled': !!uploadReason }">{{ uploading ? '上传校验中…' : '上传视频' }}<input aria-label="上传正文视频" type="file" accept="video/mp4,.mp4" :disabled="!!uploadReason" @change="upload($event, 'video')"></label></DisabledHint>
    </div>
    <p class="attachment-hint" role="status" aria-live="polite">{{ attachments > 1 ? '历史正文含多个附件，请删减至一个后保存、发布或发送；不会自动删除' : attachments ? '已添加一个附件；如需更换，请先选中并删除已有图片或视频' : '最多一个附件：图片或视频二选一；不上传则仅发送文本' }}</p>
    <p v-if="failedImage || usingLocalImage" role="alert" class="attachment-hint">{{ imageSessionError || (usingLocalImage ? '服务器图片未能加载，当前使用本次选择的本机图片预览。' : '图片未能加载，请核对登录会话。') }}<el-button text :loading="checkingImage" @click="retryImage">重新加载图片</el-button></p>
    <p v-if="failedVideo" role="alert" class="attachment-hint">{{ videoError || '视频未能加载，请重新加载。' }}<el-button text :loading="checkingVideo" @click="retryVideo">重新加载视频</el-button></p>
    <EditorContent :editor="editor" class="editor-document" @error.capture="mediaError" @load.capture="imageResult" @loadedmetadata.capture="videoResult" />
  </section>
</template>

<style scoped>.attachment-hint{margin:4px 12px 8px;font-size:12px;color:var(--fs-text-3)}.upload-label.is-disabled{opacity:.5;cursor:not-allowed}.editor-document{flex:1;min-height:0;overflow:hidden}</style>
