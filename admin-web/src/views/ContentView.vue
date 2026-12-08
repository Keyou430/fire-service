<script setup lang="ts">
import DisabledHint from '../components/common/DisabledHint.vue'
import { computed, nextTick, ref, shallowRef, onMounted, onBeforeUnmount, watch, useId } from 'vue'
import { ElAlert, ElButton, ElDialog, ElDrawer, ElMessage, ElMessageBox } from 'element-plus'
import SplitPane from '../components/layout/SplitPane.vue'
import StatusTag from '../components/common/StatusTag.vue'
import ArticleList from '../components/content/ArticleList.vue'
import CaseOutline from '../components/content/CaseOutline.vue'
import PublishBar from '../components/content/PublishBar.vue'
import ArticleProperties from '../components/content/ArticleProperties.vue'
import ArticleLinks from '../components/content/ArticleLinks.vue'
import ArticleKindPicker from '../components/content/ArticleKindPicker.vue'
import PreviewPane from '../components/preview/PreviewPane.vue'
import BodyEditor from '../components/BodyEditor.vue'
import ManualYiyiSend from '../components/ManualYiyiSend.vue'
import { api, json, type Article, type ArticlePage, type ArticleInput, type ImagePreview } from '../api'
import { editorImages, dateText, minuteInShanghai } from '../schedule'
import { createOperationId } from '../operationId'
import { readNewDraftCopies, type NewDraftCopy } from '../newDraftRecovery'
import { isFileGrant, sanitizePreview } from '../preview/sanitize'
const publicationLabels = { draft: '草稿', scheduled: '待发布', published: '已发布' }
const props = defineProps<{ permissions: string[]; initialArticleId?: string; refreshSession: (purpose?: 'edit' | 'image') => Promise<void>; recoveryKey: string }>()
const creationId = ref(''), localCopies = shallowRef<NewDraftCopy[]>([])
watch(() => props.permissions.includes('fire.content.edit'), allowed => {
  try { localCopies.value = allowed ? readNewDraftCopies(props.recoveryKey) : [] }
  catch { localCopies.value = [] }
}, { immediate: true })
const needsLogin = ref(false)
const articleLinks = ref<InstanceType<typeof ArticleLinks>>(), linkageDirty = ref(false)
const editorGeneration = ref(0), bodyEditor = ref<InstanceType<typeof BodyEditor>>()
const items = shallowRef<Article[]>([]), current = shallowRef<Article | null>(null), busy = ref(false), preview = ref('')
const filter = ref('all'), scheduledAt = ref(''), publicationRefreshError = ref('')
let publicationTimer: ReturnType<typeof setInterval> | undefined, refreshingPublication = false, disposed = false
const listCursor = ref<string | null>(null), listHasMore = ref(false)
let listGeneration = 0
const form = ref<ArticleInput>({ title: '', summary: '', content: '<p></p>', kind: 'news' })

const workspaceElement = ref<HTMLElement>(), workspaceWidth = ref(1280), viewportWidth = ref(window.innerWidth), listOpen = ref(false), listLoading = ref(false), listError = ref('')
const previewHtml = shallowRef(''), verifyState = ref<'local' | 'verifying' | 'verified' | 'stale' | 'error'>('local'), verifyError = ref(''), verifiedRevision = ref<number>(), isVerifying = ref(false)
const categoryChosen = ref(false), categoryDialogOpen = ref(false), propertiesCollapsed = ref(window.innerWidth < 1366), propertiesDrawerOpen = ref(false), scheduleOpen = ref(false)
const propertiesPanelId = 'article-properties-' + useId(), propertiesRail = ref<HTMLButtonElement>()
const inlineProperties = ref<InstanceType<typeof ArticleProperties>>(), drawerProperties = ref<InstanceType<typeof ArticleProperties>>(), manualSend = ref<InstanceType<typeof ManualYiyiSend>>()
const splitMode = ref<'split' | 'start-only' | 'end-only'>('split'), focused = ref(false), cursorSection = ref(-1), dirty = ref(false), saveAttempted = ref(false), activeAction = ref(''), actionFailure = ref('')
const narrowProperties = computed(() => viewportWidth.value < 1366)
const narrowEditor = computed(() => workspaceWidth.value - (focused.value ? 0 : propertiesCollapsed.value || narrowProperties.value ? 56 : 292) < 840)
let pendingTitleFocus = false, previousPropertiesCollapsed = false
function changeSplitMode(mode: 'split' | 'start-only' | 'end-only') { splitMode.value = narrowEditor.value && mode === 'split' ? 'start-only' : mode }
function toggleFocus() {
  if (focused.value) { focused.value = false; propertiesCollapsed.value = previousPropertiesCollapsed; changeSplitMode('split') }
  else if (narrowEditor.value) changeSplitMode(splitMode.value === 'end-only' ? 'start-only' : 'end-only')
  else { previousPropertiesCollapsed = propertiesCollapsed.value; focused.value = true; propertiesDrawerOpen.value = false; splitMode.value = 'start-only' }
}
function togglePreview() { if (focused.value) { focused.value = false; propertiesCollapsed.value = previousPropertiesCollapsed } changeSplitMode(splitMode.value === 'end-only' ? 'split' : 'end-only') }
function leaveFocus(event: KeyboardEvent) { if (!event.defaultPrevented && focused.value) { event.preventDefault(); event.stopPropagation(); toggleFocus() } }
function updateViewport() { viewportWidth.value = window.innerWidth }
watch(narrowProperties, value => { propertiesCollapsed.value = value; propertiesDrawerOpen.value = false })
watch(narrowEditor, (single, previous) => { if (focused.value) return; if (single && splitMode.value === 'split') changeSplitMode('start-only'); else if (!single && previous && splitMode.value === 'start-only') changeSplitMode('split') })
async function openProperties(focusTitle = false) {
  if (focused.value) toggleFocus()
  if (narrowProperties.value) { pendingTitleFocus = focusTitle; propertiesDrawerOpen.value = true }
  else { propertiesCollapsed.value = false; await nextTick(); if (focusTitle) await inlineProperties.value?.focusTitle() }
}
async function collapseProperties() { propertiesCollapsed.value = true; await nextTick(); propertiesRail.value?.focus() }
function drawerOpened() { if (pendingTitleFocus) { pendingTitleFocus = false; void drawerProperties.value?.focusTitle() } }
function requestNew() { if (!busy.value && props.permissions.includes('fire.content.edit')) categoryDialogOpen.value = true }
async function chooseKind(kind: ArticleInput['kind']) {
  if (busy.value || !props.permissions.includes('fire.content.edit')) return
  if (!await canLeave()) return
  select(null); creationId.value = ''; form.value.kind = kind; categoryChosen.value = true; categoryDialogOpen.value = false
  if (focused.value) toggleFocus(); changeSplitMode('split'); await openProperties(true)
}
function requestPublication(action: 'publish' | 'schedule' | 'cancel-publication' | 'withdraw') { if (action === 'schedule') scheduleOpen.value = true; else void runPublication(action) }
async function submitSchedule() { await runPublication('schedule'); if (current.value?.status === 'scheduled') scheduleOpen.value = false }
function requestSend(mode: 'immediate' | 'history') { if (!busy.value && !isVerifying.value && props.permissions.includes('fire.content.send') && (mode === 'history' || !sendReason.value)) void manualSend.value?.show(mode) }
const saveReason = computed(() => !props.permissions.includes('fire.content.edit') ? '当前身份没有内容编辑权限' : !categoryChosen.value ? '请先选择文章分类' : !canEditHere.value ? '请先撤回发布或取消预约，再编辑草稿' : '')
const publicationReason = computed(() => !props.permissions.includes('fire.content.publish') ? '当前身份没有发布权限' : !current.value ? '请先保存草稿，再确认发布' : current.value.status === 'published' ? '内容已发布，可通过下拉菜单撤回' : dirty.value || unsaved() ? '请先保存当前草稿，再确认发布' : bodyEditor.value?.isUploading() ? '请等待媒体上传完成' : '')
const sendReason = computed(() => !props.permissions.includes('fire.content.send') ? '当前身份没有邑邑发送权限' : !current.value ? '请先从内容列表选择已发布文章，或保存并发布当前文章' : current.value.status === 'scheduled' ? '文章仍在待发布；预约时间为' + dateText(current.value.scheduledAt) + '，实际发布后才能邑邑发送' : current.value.status !== 'published' ? '当前文章是草稿，请先保存并发布，再进行邑邑发送' : dirty.value || unsaved() ? '请先保存并发布当前修改，再进行邑邑发送' : '')
const editReason = computed(() => busy.value ? '正在处理文章，请稍候再编辑' : !props.permissions.includes('fire.content.edit') ? '当前身份没有内容编辑权限' : !categoryChosen.value ? '请先选择文章分类，再编辑内容' : current.value?.status === 'published' ? '已发布内容不可直接修改，请先撤回发布' : current.value?.status === 'scheduled' ? '文章已有发布预约，请先取消发布预约，再编辑草稿' : '')
let editSequence = 0, previewRequest = 0, workspaceObserver: ResizeObserver | undefined
function markEdited() { editSequence++; dirty.value = true; if (verifyState.value === 'verified' || verifyState.value === 'verifying') verifyState.value = 'stale' }
watch(() => [form.value.title, form.value.summary, form.value.kind], markEdited, { flush: 'sync' })
const displayedHtml = computed(() => verifyState.value === 'verified' ? preview.value : previewHtml.value)
const canEditHere = computed(() => props.permissions.includes('fire.content.edit') && (!current.value || current.value.status === 'draft'))
const notice = computed(() => publicationRefreshError.value || actionFailure.value || (current.value?.publicationReason ? '发布条件待核查：' + current.value.publicationReason : '') || (!props.permissions.includes('fire.content.edit') ? '当前身份没有内容编辑权限；可按授权预览或发布已保存内容。' : !canEditHere.value && current.value ? '已发布内容须先撤回；待发布内容须先取消预约，才能编辑。' : '') || '图片≤10MiB。')
async function runSave() { saveAttempted.value = true; activeAction.value = 'save'; actionFailure.value = ''; try { await save() } finally { activeAction.value = '' } }
async function runPublication(action: 'publish' | 'schedule' | 'cancel-publication' | 'withdraw') { activeAction.value = action; actionFailure.value = ''; try { await changePublication(action) } finally { activeAction.value = '' } }
async function chooseArticle(item: Article) { if (!await canLeave()) return; select(item); listOpen.value = false; if (focused.value) toggleFocus(); if (!narrowProperties.value) propertiesCollapsed.value = false; changeSplitMode('split') }
async function resolveArticleImage(source: string): Promise<string> {
  const item = current.value, generation = editorGeneration.value
  if (!item) throw new Error('请先保存文章后重新加载图片')
  const unchanged = () => !disposed && generation === editorGeneration.value && current.value?.id === item.id
  await props.refreshSession('image')
  if (!unchanged()) throw new Error('当前文章已切换，请重新加载图片')
  if (isFileGrant(source)) {
    // 限时地址可能已被清理。只取新地址，不 select()，保留正在编辑的标题和正文。
    const latest = await api<Article>('/articles/' + item.id)
    if (!unchanged() || latest.revision !== item.revision || latest.publicationVersion !== item.publicationVersion) throw new Error('文章版本已变化，请核对内容列表后重新加载图片')
    const sources = (html: string) => [...sanitizePreview(html).querySelectorAll('img')].map(img => img.getAttribute('src'))
    const index = sources(item.content).indexOf(source), fresh = sources(latest.content)[index]
    if (!fresh) throw new Error('图片引用已变化，请核对内容列表后重新加载图片')
    source = fresh
  }
  const result = await api<ImagePreview>('/articles/' + item.id + '/image-preview', json('POST', { source }))
  if (!unchanged()) throw new Error('当前文章已切换，请重新加载图片')
  return result.previewUrl
}
async function resolveArticleVideo(source: string): Promise<string> {
  const item = current.value, generation = editorGeneration.value
  await props.refreshSession('image')
  const unchanged = () => !disposed && generation === editorGeneration.value && current.value?.id === item?.id
  if (!unchanged()) throw new Error('当前文章已切换，请重新加载视频')
  let mediaSource = source
  if (isFileGrant(source)) {
    if (!item) throw new Error('请从原文章重新加载视频')
    const latest = await api<Article>('/articles/' + item.id)
    if (!unchanged() || latest.revision !== item.revision || latest.publicationVersion !== item.publicationVersion) throw new Error('文章版本已变化，请核对内容列表后重新加载视频')
    const sources = (html: string) => [...new DOMParser().parseFromString(html, 'text/html').querySelectorAll('video')].map(video => video.getAttribute('src'))
    const index = [displayedHtml.value, bodyEditor.value?.getContent() ?? form.value.content, form.value.content]
      .map(html => sources(html).indexOf(source)).find(value => value >= 0) ?? -1
    if (index < 0) throw new Error('视频引用已变化，请核对内容列表后重试')
    mediaSource = sources(latest.content)[index] || ''
    if (isFileGrant(mediaSource)) return mediaSource // 仅发送角色只读正式版，使用本次重新签发的地址。
  }
  const match = /^\/api\/fire\/(?:admin\/v1\/article-media|media)\/([a-f0-9]{32})$/.exec(mediaSource)
  if (!match) throw new Error('当前视频引用无法核对，请刷新文章后重试')
  const result = await api<{ previewUrl: string }>('/article-media/' + match[1] + '/playback', json('POST', { source, ...(item ? { articleId: item.id } : {}) }))
  if (!unchanged()) throw new Error('当前文章已切换，请重新加载视频')
  return result.previewUrl
}
onMounted(() => { if (workspaceElement.value) { workspaceWidth.value = workspaceElement.value.clientWidth; workspaceObserver = new ResizeObserver(entries => { workspaceWidth.value = entries[0]?.contentRect.width || 0 }); workspaceObserver.observe(workspaceElement.value) } window.addEventListener('resize', updateViewport) })
onBeforeUnmount(() => { disposed = true; clearInterval(publicationTimer); listGeneration++; workspaceObserver?.disconnect(); window.removeEventListener('resize', updateViewport); previewRequest++ })
const editable = computed(() => categoryChosen.value && !busy.value && props.permissions.includes('fire.content.edit') && (!current.value || current.value.status === 'draft'))
const actions = computed(() => {
  const item = current.value, allowed = !!item && props.permissions.includes('fire.content.publish')
  return { publish: allowed && item?.status !== 'published', schedule: allowed && item?.status === 'draft',
    cancel: allowed && item?.status === 'scheduled', withdraw: allowed && item?.status === 'published' }
})
const visibleItems = computed(() => items.value.filter(item => filter.value === 'all' || item.status === filter.value))
async function load(append = false) {
  if (append && (listLoading.value || !listCursor.value)) return
  const generation = ++listGeneration
  listLoading.value = true; listError.value = ''
  if (!append) { listCursor.value = null; listHasMore.value = false; items.value = [] }
  try {
    const params = new URLSearchParams()
    if (filter.value !== 'all') params.set('status', filter.value)
    if (append && listCursor.value) params.set('cursor', listCursor.value)
    const page = await api<ArticlePage>('/articles' + (params.size ? '?' + params : ''))
    if (generation !== listGeneration) return
    items.value = append ? [...items.value, ...page.items.filter(item => !items.value.some(old => old.id === item.id))] : page.items
    listHasMore.value = page.hasMore; listCursor.value = page.nextCursor ?? null
  } catch (error) { if (generation === listGeneration) { listError.value = (error as Error).message; ElMessage.error((error as Error).message) } }
  finally { if (generation === listGeneration) listLoading.value = false }
}
// Poll only the selected read-only appointment. Never replace an unsaved editor or
// apply a response after the user switches documents.
async function refreshPublication() {
  const item = current.value, generation = editorGeneration.value
  if (disposed || !item || item.status !== 'scheduled' || busy.value || isVerifying.value || refreshingPublication || dirty.value || unsaved()) return
  refreshingPublication = true
  try {
    const latest = await api<Article>('/articles/' + item.id)
    if (disposed || generation !== editorGeneration.value || current.value?.id !== item.id || busy.value || isVerifying.value || dirty.value || unsaved()) return
    publicationRefreshError.value = ''
    items.value = items.value.map(value => value.id === latest.id ? latest : value)
    if (latest.status !== item.status || latest.publicationVersion !== item.publicationVersion || latest.revision !== item.revision) select(latest)
    else current.value = latest
  } catch (error) {
    if (!disposed && generation === editorGeneration.value) publicationRefreshError.value = '预约状态刷新失败：' + (error as Error).message + '；请刷新内容列表核对，不要重复预约。'
  } finally { refreshingPublication = false }
}
onMounted(() => { publicationTimer = setInterval(() => { void refreshPublication() }, 5000) })
watch(filter, () => { void load() })
function select(item: Article | null) { publicationRefreshError.value = ''; categoryChosen.value = !!item; scheduleOpen.value = false; previewRequest++; editorGeneration.value++; current.value = item; preview.value = ''; scheduledAt.value = ''; form.value = item ? { title: item.title, summary: item.summary, content: editorImages(item.content), kind: item.kind } : { title: '', summary: '', content: '<p></p>', kind: 'news' }; previewHtml.value = form.value.content; verifyState.value = 'local'; verifyError.value = ''; verifiedRevision.value = undefined; dirty.value = false; cursorSection.value = -1; saveAttempted.value = false; actionFailure.value = '' }
function unsaved() { return linkageDirty.value || bodyEditor.value?.hasChanges() || !!current.value && (form.value.title !== current.value.title || form.value.summary !== current.value.summary || form.value.kind !== current.value.kind) }
function keepNewDraft(id: string, form: ArticleInput): string {
  try {
    sessionStorage.setItem(props.recoveryKey + ':' + id, JSON.stringify(form))
    localCopies.value = [...localCopies.value.filter(copy => copy.creationId !== id), { creationId: id, form }]
    return '本标签页已暂存本次提交，刷新后可恢复。'
  } catch { return '浏览器暂存失败，请保留编辑页并复制正文。' }
}
function removeNewDraft(id: string) {
  try {
    sessionStorage.removeItem(props.recoveryKey + ':' + id)
    localCopies.value = localCopies.value.filter(copy => copy.creationId !== id)
  } catch { ElMessage.warning('本地副本清理失败，可在本标签页手动清除') }
}
async function restoreNewDraft(copy: NewDraftCopy) {
  if (!props.permissions.includes('fire.content.edit') || !await canLeave()) return
  select(null)
  const safe = document.createElement('div')
  safe.append(sanitizePreview(copy.form.content))
  form.value = { ...copy.form, content: safe.innerHTML }
  creationId.value = copy.creationId; needsLogin.value = true; categoryChosen.value = true; dirty.value = true
  previewHtml.value = form.value.content; listOpen.value = false
  actionFailure.value = '已恢复本地草稿。请先核对内容列表，确认后再保存到服务器。'
}
async function discardNewDraft(id: string) {
  try { await ElMessageBox.confirm('清除本标签页中这篇草稿的副本？', '清除本地副本') }
  catch { return }
  removeNewDraft(id)
}
async function save(): Promise<Article | null> {
  if (!editable.value) return null
  if (bodyEditor.value?.isUploading()) { ElMessage.warning('请等待媒体上传完成'); return null }
  if (!form.value.title.trim()) { ElMessage.warning('请填写标题'); return null }
  busy.value = true
  let attemptedCreation: NewDraftCopy | undefined
  try {
    if (needsLogin.value) {
      await props.refreshSession()
      needsLogin.value = false
    }
    const existing = current.value
    const submitted = { ...form.value, content: bodyEditor.value?.getContent() ?? form.value.content }
    const options = json(existing ? 'PUT' : 'POST', {
      ...submitted,
      ...(existing ? { revision: existing.revision, publicationVersion: existing.publicationVersion } : {}),
    })
    if (!existing) {
      creationId.value ||= createOperationId()
      attemptedCreation = { creationId: creationId.value, form: submitted }
      options.headers = { 'Idempotency-Key': creationId.value }
    }
    const item = await api<Article>(existing ? '/articles/' + existing.id : '/articles', options)
    if (attemptedCreation && localCopies.value.some(copy => copy.creationId === creationId.value)) removeNewDraft(creationId.value)
    attemptedCreation = undefined
    current.value = item
    const saved = await articleLinks.value?.save(item) ?? item
    select(saved); await load(); ElMessage.success('草稿已保存')
    return saved
  } catch (error) {
    let message = (error as Error).message
    const failure = error as { status?: number; errorKey?: string }
    if (failure.errorKey === 'invalid_response' || failure.errorKey === 'request_blocked' || failure.status === 0) {
      message += '。保存结果尚未确认。请保留本页，点“核对内容列表”查看文章和修订号，再决定是否重试。'
      if (attemptedCreation) {
        needsLogin.value = true
        message += keepNewDraft(attemptedCreation.creationId, attemptedCreation.form)
      }
    } else if (failure.status === 401 || failure.errorKey === 'login_required') {
      needsLogin.value = true
      message = '登录会话未被接受。请保留本页，在新标签页从原入口登录同一账号和单位，再点保存草稿。' + message
      if (attemptedCreation) message += '。' + keepNewDraft(attemptedCreation.creationId, attemptedCreation.form)
    }
    actionFailure.value = message; ElMessage.error(message)
    return null
  } finally { busy.value = false }
}
function reviewContentList() {
  listOpen.value = true
  if (filter.value === 'all') void load()
  else filter.value = 'all' // 筛选变更会刷新列表，避免已发布筛选隐藏待核对的草稿。
}
async function showPreview() {
  if (isVerifying.value || busy.value) return
  isVerifying.value = true; saveAttempted.value = true; verifyError.value = ''; verifyState.value = 'verifying'
  try {
    const item = current.value?.status === 'draft' || !current.value ? await save() : current.value
    if (!item) { verifyState.value = 'error'; verifyError.value = '保存未完成，请核对标题、上传状态与错误提示后重试'; return }
    const request = ++previewRequest, generation = editorGeneration.value, sequence = editSequence
    verifyState.value = 'verifying'
    try {
      const result = await api<Article>('/articles/' + item.id + '/preview', json('POST', {}))
      if (request !== previewRequest || generation !== editorGeneration.value || current.value?.id !== item.id) return
      if (sequence !== editSequence) { verifyState.value = 'stale'; return }
      preview.value = editorImages(result.content); verifiedRevision.value = result.revision; verifyState.value = 'verified'
    } catch (error) { if (request === previewRequest) { verifyState.value = 'error'; verifyError.value = (error as Error).message } ElMessage.error((error as Error).message) }
  } finally { isVerifying.value = false }
}
async function changePublication(action: 'publish' | 'schedule' | 'cancel-publication' | 'withdraw') {
  if (!current.value || busy.value) return
  if (bodyEditor.value?.isUploading()) { ElMessage.warning('请等待媒体上传完成'); return }
  if ((action === 'publish' || action === 'schedule') && unsaved()) { ElMessage.warning('请先保存当前草稿，再确认发布'); return }
  const labels = { publish: '发布', schedule: '预约发布', 'cancel-publication': '取消发布', withdraw: '撤回发布' }
  try {
    const time = action === 'schedule' ? minuteInShanghai(scheduledAt.value) : undefined
    const message = action === 'withdraw' ? '撤回后员工不可见，原内容回到草稿箱继续编辑。确认撤回？' : action === 'cancel-publication' ? '取消尚未生效的预约，保留原内容回到草稿箱。确认取消？' : action === 'schedule' ? '确认按北京时间预约发布？预约前员工不可见。' : '确认立即发布已保存的当前版本？'
    await ElMessageBox.confirm(message, labels[action]); busy.value = true
    const item = await api<Article>('/articles/' + current.value.id + '/' + action, json('POST', { revision: current.value.revision, publicationVersion: current.value.publicationVersion, ...(time ? { scheduledAt: time } : {}) }))
    select(item); filter.value = item.status; await load(); ElMessage.success(action === 'withdraw' || action === 'cancel-publication' ? '原内容已回到草稿箱' : labels[action] + '已保存')
  } catch (error) { if (error instanceof Error) { actionFailure.value = error.message + '；版本冲突时请刷新列表核对，当前编辑内容已保留'; ElMessage.error(error.message + '；版本冲突时请刷新列表核对，当前编辑内容已保留') } } finally { busy.value = false }
}
async function canLeave() {
  if (busy.value || isVerifying.value || bodyEditor.value?.isUploading()) return false
  if (!dirty.value && !unsaved()) return true
  try { await ElMessageBox.confirm('当前有未保存修改，离开将丢失这些修改。确认离开？', '未保存提示'); return true } catch { return false }
}
function beforeUnload(event: BeforeUnloadEvent) { if (dirty.value || unsaved()) { event.preventDefault(); event.returnValue = '' } }
onMounted(async () => { window.addEventListener('beforeunload', beforeUnload); await load(); if (props.initialArticleId) { try { select(await api<Article>('/articles/' + props.initialArticleId)) } catch (error) { ElMessage.error((error as Error).message) } } })
onBeforeUnmount(() => window.removeEventListener('beforeunload', beforeUnload))
defineExpose({ canLeave })
</script>
<template>
  <div ref="workspaceElement" class="content-workspace" :class="{ 'is-focused': focused }" @keydown.esc.capture="leaveFocus">
    <header class="page-header">
      <div class="content-heading"><h1>资讯与固定宣导</h1><StatusTag :status="current?.status || 'draft'" :label="current ? publicationLabels[current.status] + ' · 修订 r' + current.revision : '新建草稿'" /><span v-if="dirty" class="muted" aria-live="polite">未保存</span><span v-if="isVerifying || busy" class="muted" role="status">{{ isVerifying ? '正在保存并核验…' : '正在处理…' }}</span></div>
      <PublishBar :can-edit="canEditHere" :has-article="!!current" :can-send="permissions.includes('fire.content.send')" :can-publish="permissions.includes('fire.content.publish')" :published="current?.status === 'published'" :busy="busy" :verifying="isVerifying" :active-action="activeAction" :save-reason="saveReason" :publication-reason="publicationReason" :send-reason="sendReason" :actions="actions" @save="runSave" @publication="requestPublication" @send="requestSend">
        <template #navigation><DisabledHint :reason="(busy) ? (isVerifying ? '正在核验文章，请等待完成' : '正在处理文章，请等待当前操作完成') : ''"><el-button :disabled="busy" :type="listError ? 'danger' : undefined" @click="listOpen = true">内容列表{{ listError ? ' · 加载失败' : ' (' + items.length + ')' }}</el-button></DisabledHint><DisabledHint :reason="(busy || !permissions.includes('fire.content.edit')) ? (busy ? '正在处理文章，请稍候' : '当前身份没有内容编辑权限') : ''"><el-button :disabled="busy || !permissions.includes('fire.content.edit')" @click="requestNew">新建</el-button></DisabledHint></template>
      </PublishBar>
    </header>
    <div v-if="localCopies.length && permissions.includes('fire.content.edit')" class="draft-copies" aria-label="本标签页的草稿副本">
      <div v-for="copy in localCopies" :key="copy.creationId">
        <span>本地副本 · {{ copy.form.title }}</span>
        <el-button text :disabled="busy || isVerifying" @click="restoreNewDraft(copy)">恢复本地草稿</el-button>
        <el-button text :disabled="busy || isVerifying" @click="discardNewDraft(copy.creationId)">清除副本</el-button>
      </div>
    </div>
    <ArticleLinks ref="articleLinks" :article="current" :editable="editable" @dirty="linkageDirty = $event" />
    <div class="content-main">
      <div v-if="!narrowProperties" :id="propertiesPanelId" class="properties-column" :class="{ 'is-collapsed': propertiesCollapsed || focused }" :aria-hidden="propertiesCollapsed || focused || undefined" :inert="propertiesCollapsed || focused || undefined"><div class="properties-column-inner"><ArticleProperties ref="inlineProperties" v-model="form" :editable="editable" :disabled-reason="editReason" :chosen="categoryChosen" :save-attempted="saveAttempted" collapsible @collapse="collapseProperties" /></div></div>
      <button v-if="!focused && (propertiesCollapsed || narrowProperties)" ref="propertiesRail" type="button" class="properties-rail" aria-label="展开文章属性" :aria-controls="!narrowProperties ? propertiesPanelId : undefined" :aria-expanded="propertiesDrawerOpen" @click="openProperties()"><span aria-hidden="true">›</span><span>文章属性</span></button>
      <div class="editor-preview">
        <SplitPane :mode="splitMode" @update:mode="changeSplitMode" compact storage-key="fire-admin:split:content" :default-ratio=".64" :min-start="440" :min-end="360" :breakpoint="0" collapsible>
          <template #start>
            <section class="editor-workspace" aria-label="文章编辑工作区">
              <div v-if="!categoryChosen" class="category-gate"><div><h2>先选择文章分类</h2><p class="muted">选定分类后填写标题和正文；保存前不会创建后台记录。</p><ArticleKindPicker :disabled="!permissions.includes('fire.content.edit')" disabled-reason="当前身份没有内容编辑权限" @choose="chooseKind" /></div></div>
              <div v-else class="body-workspace">
                <BodyEditor ref="bodyEditor" :article-id="current?.id" :model-value="form.content" :reset-key="editorGeneration" :refresh-image-session="() => refreshSession('image')" :resolve-image="resolveArticleImage" :resolve-video="resolveArticleVideo" :disabled="!editable" :disabled-reason="editReason" :max-image-bytes="10 * 1024 * 1024" @error="ElMessage.error" @preview="previewHtml = $event" @change="markEdited" @cursor-section="cursorSection = $event">
                  <template v-if="splitMode === 'start-only'" #actions><div class="editor-pane-actions"><el-button text @click="toggleFocus">{{ focused ? '展开工作台' : '查看预览' }}</el-button><el-button v-if="!narrowEditor" text @click="togglePreview">预览全屏</el-button></div></template>
                </BodyEditor>
                <CaseOutline v-show="previewHtml.includes('<h2')" :html="previewHtml" :disabled="!editable" :disabled-reason="editReason" @focus="bodyEditor?.focusSection($event)" @insert="bodyEditor?.insertCase()" />
                <el-alert v-if="actionFailure || !canEditHere" :title="notice" :type="actionFailure ? 'error' : 'warning'" :closable="false" class="editor-notice"><el-button v-if="actionFailure" text @click="reviewContentList">核对内容列表</el-button></el-alert>
              </div>
            </section>
          </template>
          <template #end><PreviewPane @error.capture="bodyEditor?.mediaError($event)" @load.capture="bodyEditor?.imageResult($event)" @loadedmetadata.capture="bodyEditor?.videoResult($event)" :title="form.title" :summary="form.summary" :kind="form.kind" :html="displayedHtml" :published-at="current?.publishedAt" :verify-state="verifyState" :revision="verifiedRevision" :error="verifyError" :cursor-section="cursorSection"><template #actions><el-button text @click="toggleFocus">{{ narrowEditor ? '返回编辑' : '专注编辑' }}</el-button><el-button v-if="!narrowEditor" text @click="togglePreview">{{ splitMode === 'end-only' ? '退出全屏' : '预览全屏' }}</el-button></template></PreviewPane></template>
        </SplitPane>
      </div>
    </div>
    <ManualYiyiSend v-if="permissions.includes('fire.content.send')" ref="manualSend" :key="current ? current.id + ':' + current.publicationVersion : 'task-history'" :article="current" :can-send="permissions.includes('fire.content.send')" :show-trigger="false" />
    <el-drawer v-model="listOpen" title="内容列表" direction="ltr" size="min(320px, 100vw)" append-to-body><ArticleList v-model:filter="filter" :items="visibleItems" :current-id="current?.id" :busy="busy" :loading="listLoading" :error="listError" :has-more="listHasMore" @select="chooseArticle" @refresh="load()" @load-more="load(true)" /></el-drawer>
    <el-drawer v-if="narrowProperties" v-model="propertiesDrawerOpen" title="文章属性" direction="ltr" size="min(320px, 100vw)" append-to-body @opened="drawerOpened"><ArticleProperties ref="drawerProperties" v-model="form" :editable="editable" :disabled-reason="editReason" :chosen="categoryChosen" :save-attempted="saveAttempted" /><template #footer><el-button @click="propertiesDrawerOpen = false">返回正文</el-button></template></el-drawer>
    <el-dialog v-model="categoryDialogOpen" title="选择文章分类" width="min(540px, 94vw)" :close-on-click-modal="false"><ArticleKindPicker :disabled="busy" disabled-reason="正在处理文章，请稍候再选择分类" @choose="chooseKind" /></el-dialog>
    <el-dialog v-model="scheduleOpen" title="定时发布" width="min(440px, 94vw)" :close-on-click-modal="!busy" :close-on-press-escape="!busy" :show-close="!busy"><label class="schedule-label">预约发布时间（北京时间）<DisabledHint :reason="(busy || isVerifying) ? (isVerifying ? '正在核验文章，请等待完成' : '正在处理文章，请等待当前操作完成') : ''"><input v-model="scheduledAt" aria-label="预约发布时间（北京时间）" type="datetime-local" step="60" :disabled="busy || isVerifying"></DisabledHint></label><p class="muted">精确到分钟；确认时仍会校验时间并再次确认发布。</p><p v-if="actionFailure" role="alert">{{ actionFailure }}</p><template #footer><DisabledHint :reason="(busy) ? (isVerifying ? '正在核验文章，请等待完成' : '正在处理文章，请等待当前操作完成') : ''"><el-button :disabled="busy" @click="scheduleOpen = false">取消</el-button></DisabledHint><DisabledHint :reason="(busy) ? '正在处理，请等待当前操作完成' : (busy || isVerifying) ? (isVerifying ? '正在核验文章，请等待完成' : '正在处理文章，请等待当前操作完成') : ''"><el-button type="primary" :loading="busy" :disabled="busy || isVerifying" @click="submitSchedule">确认定时发布</el-button></DisabledHint></template></el-dialog>
  </div>
</template>
<style scoped>
.content-workspace{height:100%;min-height:0;display:flex;flex-direction:column}
.content-workspace>.page-header{flex:none;align-items:center;margin-bottom:12px;gap:10px;flex-wrap:wrap}
.content-heading{display:flex;align-items:center;gap:10px;min-width:0;flex-wrap:wrap}
.draft-copies{max-height:7rem;overflow:auto;flex:none}.draft-copies>div{display:flex;align-items:center;gap:8px;flex-wrap:wrap}.draft-copies span{overflow-wrap:anywhere}
.page-header h1{margin:0;font-size:18px;line-height:28px}
.content-workspace>:deep(.article-links){flex:none;max-height:210px;overflow:auto;margin-bottom:8px}
.content-main{flex:1;min-height:0;min-width:0;display:flex;gap:12px}
.properties-column{width:280px;flex:none;min-height:0;overflow:hidden;transition:width var(--fs-motion-slow) var(--fs-motion-ease),opacity var(--fs-motion-fast) ease,margin-right var(--fs-motion-slow) var(--fs-motion-ease)}
.properties-column-inner{width:280px;height:100%;min-height:0}
.properties-column.is-collapsed{width:0;opacity:0;margin-right:-12px;pointer-events:none}
.properties-rail{width:44px;flex:none;display:flex;align-items:center;flex-direction:column;gap:16px;padding:14px 6px;border:1px solid var(--fs-border);border-radius:8px;background:var(--fs-surface-sunken);color:var(--fs-text-2);cursor:pointer}
.properties-rail>span:last-child{writing-mode:vertical-rl;letter-spacing:4px;font-size:13px}
.properties-rail:hover{color:var(--fs-primary);background:var(--fs-primary-soft)}
.editor-preview{flex:1;min-height:0;min-width:0}
.editor-workspace{height:100%;min-height:0;display:flex;flex-direction:column;background:var(--fs-surface);border:1px solid var(--fs-border);border-radius:8px;overflow:hidden}
.body-workspace{flex:1;min-height:0;display:flex;flex-direction:column}
.body-workspace>.case-outline{flex:none;padding:4px 8px;border-radius:0;border-inline:0}
.body-workspace>.body-editor{flex:1;min-height:0;display:flex;flex-direction:column;border:0;border-radius:0}
.body-workspace :deep(.editor-toolbar){flex:none;height:48px;min-height:48px;padding:6px 8px;gap:2px;flex-wrap:nowrap;overflow-x:auto;scrollbar-width:thin}
.body-workspace :deep(.editor-toolbar>.el-button){padding:6px 8px;height:28px}
.body-workspace :deep(.editor-toolbar .upload-label){padding:4px 8px;flex-shrink:0}
.body-workspace :deep(.editor-toolbar input[type=file]){width:1px;height:1px;position:absolute;opacity:0;overflow:hidden}
.body-workspace :deep(.upload-label:focus-within){outline:2px solid var(--fs-primary);outline-offset:2px}
.body-workspace :deep(.tiptap){height:100%;min-height:0;max-height:none;padding:20px 24px;font-size:16px;line-height:1.9;scrollbar-gutter:stable}
.editor-pane-actions{display:flex;align-items:center;gap:2px;flex:none;margin-right:8px;border-right:1px solid var(--fs-border);padding-right:8px}
.editor-pane-actions .el-button{height:28px;padding:4px 6px;font-size:12px}
.editor-pane-actions .el-button+.el-button{margin-left:0}
.is-focused .body-workspace :deep(.tiptap){padding-inline:max(24px,calc((100% - 1000px)/2))}
.category-gate{height:100%;display:grid;place-items:center;overflow:auto;padding:24px}
.category-gate>div{width:min(100%,540px)}
.category-gate h2{font-size:20px;margin-bottom:8px}
.category-gate .muted{margin:0 0 24px}
.editor-notice{flex:none;width:auto;margin:8px 12px;padding:8px 12px}
.schedule-label{display:flex;flex-direction:column;gap:12px}
.schedule-label input{width:100%;max-width:100%}
@media(max-width:1100px){.content-workspace>.page-header{align-items:flex-start}.page-header>.workbench-actions{margin-left:auto}}
@media(max-width:700px){.page-header h1{font-size:17px}.content-workspace>.page-header{gap:6px}.content-heading{gap:8px}.content-main{gap:8px}.properties-rail{width:44px;padding:12px 4px}.body-workspace :deep(.tiptap){padding:14px 16px}.editor-notice{margin:8px}.content-main :deep(.workspace-split){height:100%;min-height:0}.category-gate{padding:16px}}
@media(max-width:700px) and (max-height:650px){.content-workspace{min-height:500px}}
</style>
