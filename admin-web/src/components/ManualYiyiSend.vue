<script setup lang="ts">
import { createOperationId } from '../operationId'
import DisabledHint from './common/DisabledHint.vue'
import { computed, ref, shallowRef, onBeforeUnmount, watch } from 'vue'
import { ElAlert, ElButton, ElDialog, ElEmpty } from 'element-plus'
import { api, json, ApiError, type Article, type YiyiCapabilities, type YiyiPreview, type YiyiTask, type YiyiTaskPage, type YiyiDiagnostic } from '../api'
import { dateText } from '../schedule'

const props = defineProps<{ article: Article | null; canSend: boolean; showTrigger?: boolean }>()
const open = ref(false), loading = ref(false), checking = ref(false), submitting = ref(false), refreshing = ref(false)
const error = ref(''), capability = shallowRef<YiyiCapabilities | null>(null)
const preview = shallowRef<YiyiPreview | null>(null), result = shallowRef<YiyiTask | null>(null), history = shallowRef<YiyiTask[]>([])
const attempted = ref(false), requestKey = ref(''), sendMode = ref<'immediate' | 'schedule' | 'history'>('immediate')
let generation = 0, previewGeneration = 0, attemptContext = ''
const articleContext = () => JSON.stringify([props.article?.id, props.article?.status, props.article?.publishedRevision, props.article?.publicationVersion])
const protocolMatches = computed(() => capability.value?.recipientPolicy === 'configured' && capability.value.immediateOnly === true)
const available = computed(() => capability.value?.available === true && protocolMatches.value && sendMode.value === 'immediate' && props.article?.status === 'published' && props.canSend)
const canCheck = computed(() => available.value && !loading.value && !submitting.value && !checking.value && !refreshing.value && !attempted.value)
// 兼容生成类型更新前后的可选字段；未知值仍须拒绝确认。
const deliveryFormat = (value: YiyiPreview | YiyiTask): unknown => (value as { deliveryFormat?: unknown }).deliveryFormat
const validPreview = computed(() => {
  const value = preview.value
  if (!value || typeof value.notificationText !== 'string' || !value.notificationText.trim()) return false
  // 只接受已知的文字、视频网址和图片快照；旧视频卡片必须重新同步。
  const format = deliveryFormat(value)
  if (format === 'video_link') return value.attachmentType === null && value.messageCount === 1
  if (format != null) return false
  return value.attachmentType === null ? value.messageCount === 1
    : value.attachmentType === 'image' && value.messageCount === 2
})
const canConfirm = computed(() => canCheck.value && !!preview.value && !!requestKey.value && preview.value.eligibleCount !== 0 && validPreview.value)
const capabilityReason = computed(() => !capability.value ? '发送能力尚未核实，不能发送' : !capability.value.available ? capability.value.reason || '邑邑发送接口尚未接入，不能发送' : !protocolMatches.value ? '当前接收人策略与固定接收人、仅立即发送协议不一致，不能发送' : '')
const checkReason = computed(() => !props.canSend ? '当前身份没有邑邑发送权限' : sendMode.value === 'schedule' ? '当前协议不支持预约发送' : props.article?.status !== 'published' ? '请先发布文章，再核对发送内容' : attempted.value ? '本次提交已锁定，请查询本地记录，不要重复发送' : loading.value ? '正在读取发送能力与本地记录，请稍候' : checking.value ? '正在同步并核验发送内容，请稍候'  : submitting.value ? '正在提交，请勿重复操作' : refreshing.value ? '正在查询本地记录，请稍候' : capabilityReason.value)
const confirmReason = computed(() => canConfirm.value ? '' : checkReason.value || (!preview.value ? '请先核对发送内容，再人工确认立即发送' : !validPreview.value ? '预览不完整或消息条数不正确，请重新同步核对；缺少附件时请先补齐' : '上游已明确报告没有可发送账号'))
const labels: Record<string, string> = { scheduled: '历史预约记录', cancelled: '历史已取消记录', submitting: '提交中，结果待核查', accepted: '上游报告全部完整成功', partial: '上游报告部分成功', failed: '上游报告发送失败', unknown: '发送结果未知，需人工核查', blocked: '发送已阻断，需核查', done: '上游任务已结束，需核对回执' }
const countText = (value: number | null | undefined) => value == null ? '未知' : value + ' 人'
const accountCount = (value: string[] | null | undefined) => value == null ? '未知' : value.length + ' 个'
function diagnosticText(value: YiyiDiagnostic) {
  return [
    '来源：' + value.source, '阶段：' + value.stage, '诊断码：' + value.code, '说明：' + value.message,
    value.httpStatus != null ? 'HTTP：' + value.httpStatus : '',
    value.businessCode != null ? '业务码：' + value.businessCode : '',
    value.upstreamCode != null ? '上游码：' + value.upstreamCode : '',
    value.upstreamMessage != null ? '上游消息：' + value.upstreamMessage : '',
    value.upstreamRequestId != null ? '关联号：' + value.upstreamRequestId : ''
  ].filter(Boolean).join('；')
}
function errorText(failure: unknown) {
  if (!(failure instanceof ApiError)) return (failure as Error).message
  return [failure.message, failure.errorKey ? '错误码：' + failure.errorKey : '', failure.diagnostic ? diagnosticText(failure.diagnostic) : ''].filter(Boolean).join('；')
}
function taskLabel(task: YiyiTask) {
  return task.status === 'accepted' && (task.notifyOk == null || task.notifyFail == null) ? '历史渠道受理，逐账号结果待核查' : labels[task.status] || '结果待核查'
}
function outcomeText(status: string) {
  if (status === 'accepted' && (result.value?.notifyOk == null || result.value?.notifyFail == null)) return '历史渠道受理记录缺少最新逐账号回执，不能据此判定全部送达或已读。'
  if (status === 'accepted') return '上游报告所有账号的全部消息均完整发送成功，但不代表成员已读。'
  if (status === 'partial' || status === 'failed') return '部分消息仍可能已经送达；失败不会撤回已送达消息，不要直接重复发送。'
  if (status === 'unknown' || status === 'submitting') return '结果尚未确认；不得自动重试或更换幂等键重发，请查询本地记录并由维护人员核查。'
  if (status === 'done') return '上游 done 不代表全部账号成功，必须核对失败与未知回执。'
  if (status === 'scheduled' || status === 'cancelled') return '仅展示历史记录；当前协议不支持新建或取消预约发送。'
  return '请核对本地记录，由维护人员确认处理结果。'
}
function invalidate() { previewGeneration++; preview.value = null; if (!attempted.value) requestKey.value = '' }
function close() { generation++; invalidate(); loading.value = false; refreshing.value = false; open.value = false }
onBeforeUnmount(() => { generation++; previewGeneration++ })
watch([() => props.canSend, articleContext], () => { if (open.value) close() })

async function loadHistory() {
  if (!props.canSend || !open.value || sendMode.value === 'schedule') return
  const current = generation
  const path = sendMode.value === 'history' ? '/manual-yiyi/tasks' : '/articles/' + encodeURIComponent(props.article!.id) + '/yiyi/tasks'
  const page = await api<YiyiTaskPage>(path)
  if (current !== generation || !open.value || !props.canSend) return
  history.value = page.items
}
async function show(mode: 'immediate' | 'schedule' | 'history') {
  if (!props.canSend || submitting.value || mode === 'immediate' && props.article?.status !== 'published') return
  const current = ++generation, context = articleContext()
  const keepAttempt = attempted.value && attemptContext === context
  if (!keepAttempt) { attempted.value = false; requestKey.value = ''; result.value = null; error.value = '' }
  open.value = true; sendMode.value = mode; history.value = []; capability.value = null
  refreshing.value = false; invalidate(); loading.value = mode !== 'schedule'
  if (mode === 'schedule') return
  try {
    if (mode === 'history') { await loadHistory(); return }
    const value = await api<YiyiCapabilities>('/manual-yiyi/capabilities')
    if (current !== generation || !open.value || !props.canSend) return
    capability.value = value
    await loadHistory()
  } catch (failure) { if (current === generation && open.value) error.value = errorText(failure) }
  finally { if (current === generation) loading.value = false }
}
async function check() {
  if (!canCheck.value || !props.article) return
  invalidate(); const token = previewGeneration, current = generation
  checking.value = true; error.value = ''
  const controller = new AbortController(), timeout = setTimeout(() => controller.abort(), 180000)
  try {
    const value = await api<YiyiPreview>('/articles/' + encodeURIComponent(props.article.id) + '/yiyi/previews', { ...json('POST', {
      publishedRevision: props.article.publishedRevision, publicationVersion: props.article.publicationVersion, scope: 'configured'
    }), signal: controller.signal })
    if (token !== previewGeneration || current !== generation || !open.value || !props.canSend) return
    preview.value = value; requestKey.value = createOperationId()
  } catch (failure) { if (token === previewGeneration && current === generation && open.value) error.value = controller.signal.aborted ? '同步核验超时，结果未知，请稍后重新核对。' : failure instanceof ApiError ? errorText(failure) : '同步核验结果未知，请稍后重新核对。' }
  finally { clearTimeout(timeout); checking.value = false }
}
async function confirm() {
  if (!canConfirm.value || !preview.value) return
  const current = generation
  attempted.value = true; attemptContext = articleContext(); submitting.value = true; error.value = ''
  const controller = new AbortController(), timeout = setTimeout(() => controller.abort(), 35000)
  let confirmReturned = false
  try {
    const value = await api<YiyiTask>('/manual-yiyi/previews/' + encodeURIComponent(preview.value.id) + '/confirm', { ...json('POST', { requestKey: requestKey.value, confirm: true }), signal: controller.signal })
    confirmReturned = true
    if (current !== generation || !open.value || !props.canSend) return
    result.value = value
    await loadHistory()
  } catch (failure) {
    if (!confirmReturned && failure instanceof ApiError && failure.status === 409 && failure.errorKey === 'yiyi_preview_format_changed') {
      attempted.value = false; attemptContext = ''; invalidate()
      if (current === generation && open.value) error.value = errorText(failure)
    } else if (current === generation && open.value) error.value = '提交结果未能确认。本次提交已锁定，不会自动重试或更换幂等键；请查询记录，由维护人员核查。' + (failure instanceof ApiError ? '；' + errorText(failure) : '')
  } finally { clearTimeout(timeout); submitting.value = false }
}
async function refresh() {
  if (!props.canSend || !open.value || sendMode.value === 'schedule' || loading.value || refreshing.value || submitting.value || checking.value) return
  const current = generation
  refreshing.value = true; error.value = ''
  try {
    if (result.value) {
      const path = '/manual-yiyi/tasks/' + encodeURIComponent(result.value.id)
      const value = result.value.upstreamQueryAvailable === true
        ? await api<YiyiTask>(path + '/refresh', json('POST', {}))
        : await api<YiyiTask>(path)
      if (current !== generation || !open.value || !props.canSend) return
      result.value = value
    }
    await loadHistory()
  } catch (failure) { if (current === generation && open.value) error.value = errorText(failure) }
  finally { if (current === generation) refreshing.value = false }
}
function viewTask(item: YiyiTask) {
  if (!props.canSend || submitting.value || refreshing.value || checking.value) return
  result.value = item; invalidate()
}
defineExpose({ show })
</script>
<template>
  <DisabledHint v-if="showTrigger !== false" :reason="!canSend ? '当前身份没有邑邑发送权限' : article?.status !== 'published' ? '请先选择已发布文章，再进行邑邑发送' : ''"><el-button :disabled="!canSend || article?.status !== 'published'" @click="show('immediate')">邑邑发送</el-button></DisabledHint>
  <el-dialog :model-value="open" :title="sendMode === 'history' ? '发送记录' : sendMode === 'schedule' ? '预约发送不受支持' : '邑邑发送'" width="min(760px, 94vw)" :close-on-click-modal="!submitting" :close-on-press-escape="!submitting" :show-close="!submitting" @update:model-value="value => { if (!value && !submitting) close() }">
    <div class="yiyi-send">
      <el-alert v-if="sendMode === 'schedule'" title="当前协议不支持预约发送，不会核对或提交发送。请关闭后选择立即发送。" type="warning" :closable="false" />
      <template v-else>
        <p v-if="sendMode === 'immediate' && article"><strong>{{ article.title }}</strong> · 正式版 {{ article.publishedRevision }}</p>
        <p v-else class="muted">本人最近发送记录，包含已撤回文章；查看记录不会读取草稿正文或再次发送。</p>
        <p class="muted">接收人由上游后端固定配置，本页不能选择或更改接收人。发布文章不会自动发送，必须人工核对并确认立即发送。</p>
        <p class="muted">纯文字发送 1 条；图片发送 2 条，第 1 条为文字、第 2 条为图片；视频的正文和可点击普通网址合为 1 条文字，用户可点击观看。文本上限为 1000 个 Unicode 码点，包含视频网址，不自动拆分。</p>
        <el-alert v-if="sendMode === 'immediate' && !loading && capabilityReason" :title="capabilityReason" type="warning" :closable="false" />
        <el-alert v-if="error" :title="error" type="error" :closable="false" role="alert" />
        <section v-if="available" class="yiyi-check" aria-label="发送核对单">
          <h3>后端固定接收人 · 立即发送</h3>
          <p>将本地正式版同步至上游并核验，通过后还需人工另行确认立即发送；同步核验不会自动通知。草稿含长视频时同步可能耗时较长，请在 180 秒内耐心等待。</p>
          <p v-if="checking" role="status" aria-live="polite">正在同步并核验发送内容，请勿重复操作。</p>
          <DisabledHint v-if="!attempted" :reason="canCheck ? '' : checkReason"><el-button :disabled="!canCheck" :loading="checking" @click="check">同步并核对发送内容</el-button></DisabledHint>
          <section v-if="preview && !attempted" class="yiyi-review" aria-label="发送前核对">
            <p>文章：{{ preview.title }} · 正式版 {{ preview.publishedRevision }}</p><p>范围：{{ preview.scopeLabel }}</p>
            <p>文本：{{ preview.textCodePoints == null ? '未知' : preview.textCodePoints + ' 个 Unicode 码点' }}</p>
            <p>第1条文字预览：</p>
            <div v-if="preview.notificationText != null" class="yiyi-notification-text" aria-label="第1条文字预览">{{ preview.notificationText }}</div>
            <p v-else class="muted">暂无文字预览</p>
            <p>{{ preview.attachmentType === null ? '附件' : '第2条附件' }}：{{ deliveryFormat(preview) === 'video_link' ? '视频网址（已包含在文字中，点击观看）' : preview.attachmentType === 'image' ? '图片' : preview.attachmentType === 'video' ? '旧视频卡片（不可发送，请重新同步）' : preview.attachmentType === null ? '无附件，仅发送文字' : '暂无附件预览' }}</p>
            <p v-if="preview.messageCount != null">消息条数：{{ preview.messageCount }}</p>
            <p v-if="!validPreview" role="status">预览不完整或消息条数与附件不匹配，请重新同步核对。</p>
            <p>总人数：{{ countText(preview.totalCount) }}；可发送：{{ countText(preview.eligibleCount) }}；未绑定：{{ countText(preview.unboundCount) }}</p>
            <p class="muted">未知人数不等于零；本页不推测上游配置的接收账号。</p>
            <p class="muted">核对有效至 {{ dateText(preview.expiresAt) }}，确认时后端会再次检查文章版本。</p>
          </section>
          <DisabledHint v-if="!attempted || submitting" :reason="confirmReason"><el-button type="primary" :disabled="!canConfirm" :loading="submitting" @click="confirm">确认立即发送</el-button></DisabledHint>
        </section>
        <p v-if="attempted" role="status">本次提交已锁定，不会自动重试或更换幂等键。请查询本地记录，勿重复发送。</p>
        <section v-if="result" class="yiyi-review" aria-label="发送结果" aria-live="polite">
          <h3>{{ taskLabel(result) }}</h3><p>本地任务：{{ result.id }}</p><p v-if="result.providerTaskId">上游任务编号：{{ result.providerTaskId }}</p>
          <p>{{ result.title }} · 正式版 {{ result.publishedRevision }} · {{ result.scopeLabel }}</p>
          <p>{{ outcomeText(result.status) }}</p>
          <p v-if="deliveryFormat(result) === 'video_link'">发送方式：视频正文和网址合为 1 条文字。</p>
          <p v-if="result.scheduledAt">历史预约时间：{{ dateText(result.scheduledAt) }}</p>
          <p>目标账号：{{ accountCount(result.notifyAccounts) }}；完整成功：{{ accountCount(result.notifyOk) }}；失败：{{ accountCount(result.notifyFail) }}</p>
          <p v-if="result.deliveryMayBePartial">部分消息可能已经送达，不能把失败视为完全未发送。</p>
          <p v-if="result.reason">{{ result.reason }}</p>
          <p v-if="result.lastQueriedAt">最近查询时间：{{ dateText(result.lastQueriedAt) }}</p>
          <p v-if="result.upstreamStatus != null">上游状态：{{ result.upstreamStatus }}（不代表消息已送达）</p>
          <p v-for="(diagnostic, index) in result.diagnostics || []" :key="index">{{ diagnosticText(diagnostic) }}</p>
        </section>
        <p class="muted">查询只读取结果，不会重新发送。未取得上游任务号的未知结果无法匹配上游任务；上游不提供逐消息原因时无法展示具体原因。</p>
        <div class="actions"><DisabledHint :reason="loading || submitting || checking ? '正在处理发送操作，请稍候' : refreshing ? '正在查询本地记录，请稍候' : ''"><el-button :loading="refreshing" :disabled="!canSend || loading || submitting || checking" @click="refresh">{{ result?.upstreamQueryAvailable === true ? '查询上游结果' : '查询本地记录' }}</el-button></DisabledHint></div>
        <section v-if="history.length"><h3>本人最近发送记录</h3><ul class="yiyi-history"><li v-for="item in history" :key="item.id"><DisabledHint :reason="submitting || refreshing || checking ? '正在处理，请稍候' : ''" block><button type="button" :disabled="!canSend || submitting || refreshing || checking" @click="viewTask(item)">{{ sendMode === 'history' ? item.title + ' · ' : '' }}{{ taskLabel(item) }} · 正式版 {{ item.publishedRevision }} · {{ item.scopeLabel }} · {{ dateText(item.createdAt) }}</button></DisabledHint></li></ul></section>
        <el-empty v-if="sendMode === 'history' && !loading && !history.length && !error" description="暂无本人发送记录" :image-size="64" />
        <p v-if="loading" role="status">{{ sendMode === 'history' ? '正在读取本地发送记录…' : '正在核对发送能力与本地记录…' }}</p>
      </template>
    </div>
    <template #footer><DisabledHint :reason="submitting ? '正在提交，请等待本次操作完成' : ''"><el-button :disabled="submitting" @click="close">关闭</el-button></DisabledHint></template>
  </el-dialog>
</template>
<style scoped>
.yiyi-send{display:grid;gap:12px}.yiyi-send p,.yiyi-send h3{margin:0;overflow-wrap:anywhere}.yiyi-check{display:grid;gap:12px;padding:16px;background:var(--fs-surface-sunken);border:1px solid var(--fs-border);border-radius:8px}.yiyi-review{display:grid;gap:8px;padding:14px;background:var(--fs-surface);border:1px solid var(--fs-border);border-radius:6px}.yiyi-notification-text{white-space:pre-wrap;overflow-wrap:anywhere;max-height:320px;overflow:auto}.yiyi-history{list-style:none;padding:0;max-height:160px;overflow:auto}.yiyi-history button{text-align:left;padding:10px;width:100%;border:1px solid var(--fs-border);background:var(--fs-surface);border-radius:4px;color:var(--fs-text-1)}.yiyi-check .el-button+.el-button{margin-left:0}
</style>
