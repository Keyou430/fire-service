<script setup lang="ts">
import { createOperationId } from '../operationId'
import DisabledHint from './common/DisabledHint.vue'
import { ref, onMounted, onBeforeUnmount } from 'vue'
import { ElAlert, ElButton, ElDialog, ElMessage, ElMessageBox } from 'element-plus'
import { api, json, type Article } from '../api'
import { dateText, minuteInShanghai } from '../schedule'
const props = defineProps<{ article: Article | null; eligible: boolean; eligibleReason?: string }>()
type Receipt = { articleId: string; title: string; publicationVersion: number; status: string; accounts: string[]; notifyOk: string[]; notifyFail: string[]; upstreamContentId: string | null; upstreamTaskId: string | null; reason: string; reused?: boolean; sendMode?: 'immediate' | 'schedule'; scheduledAt?: string | null; schedulerOwner?: 'independent'; startedAt?: string | null; submittedAt?: string | null; cancelledAt?: string | null }
const open = ref(false), busy = ref(false), history = ref(false), result = ref<Receipt | null>(null), records = ref<Receipt[]>([]), error = ref('')
const schedule = ref(false), scheduledAt = ref('')
let requestKey = '', refreshing = false, timer: ReturnType<typeof setInterval> | undefined
onMounted(() => { timer = setInterval(() => { if (open.value && !busy.value && (result.value?.status === 'scheduled' || result.value?.status === 'unknown' || history.value)) void refresh() }, 5000) })
onBeforeUnmount(() => clearInterval(timer))
async function refresh() {
  if (refreshing) return
  refreshing = true
  try { records.value = (await api<{ items: Receipt[] }>('/local-test-yiyi/records')).items; const previous = result.value; if (previous) result.value = records.value.find(item => item.articleId === previous.articleId && item.publicationVersion === previous.publicationVersion) || previous }
  catch (failure) { error.value = (failure as Error).message }
  finally { refreshing = false }
}
async function show(mode: 'send' | 'schedule' | 'history') {
  if (mode !== 'history' && (!props.article || !props.eligible)) return
  schedule.value = mode === 'schedule'; scheduledAt.value = ''; history.value = mode === 'history'; result.value = null; error.value = ''; requestKey = createOperationId(); open.value = true
  await refresh()
  if (!history.value && props.article) result.value = records.value.find(item => item.articleId === props.article?.id && item.publicationVersion === props.article.publicationVersion) || null
}
async function confirm() {
  if (!props.article || !props.eligible || busy.value || result.value) return
  let planned: string | undefined
  try { if (schedule.value) planned = minuteInShanghai(scheduledAt.value) } catch (failure) { error.value = (failure as Error).message; return }
  busy.value = true; error.value = ''
  const controller = new AbortController(), timer = setTimeout(() => controller.abort(), 45000)
  try {
    result.value = await api<Receipt>('/local-test-yiyi/articles/' + props.article.id + '/send', { ...json('POST', { revision: props.article.revision, publicationVersion: props.article.publicationVersion, requestKey, confirm: true, ...(planned ? { sendMode: 'schedule', scheduledAt: planned } : {}) }), signal: controller.signal })
    ElMessage.info('测试接口已返回，请以逐账号回执及实际收件为准')
    await refresh()
  } catch (failure) { error.value = (failure as Error).message + '；请查询原测试记录，不要重复发送。'; await refresh(); result.value = records.value.find(item => item.articleId === props.article?.id && item.publicationVersion === props.article?.publicationVersion) || null }
  finally { clearTimeout(timer); busy.value = false }
}
function canCancel(item: Receipt) {
  return item.sendMode === 'schedule' && (item.schedulerOwner === 'independent'
    ? item.status === 'scheduled'
    : !!item.upstreamTaskId && ['scheduled', 'blocked', 'unknown', 'cancelling'].includes(item.status))
}
async function cancelReceipt(item: Receipt) {
  if (busy.value || !canCancel(item)) return
  try {
    await ElMessageBox.confirm(item.schedulerOwner === 'independent'
      ? '确认取消此预约？仅未被后台领取的任务可取消，不会发送消息；原记录继续保留防重。'
      : '确认取消这条旧上游预约？将查询并取消原任务，再核实取消结果；不会补发或自动转成本地预约。',
    '取消预约发送', { type: 'warning', confirmButtonText: '确认取消原预约', cancelButtonText: '保留预约' })
  } catch { return }
  busy.value = true; error.value = ''
  try {
    const updated = await api<Receipt>('/local-test-yiyi/articles/' + item.articleId + '/cancel', json('POST', {
      publicationVersion: item.publicationVersion, upstreamTaskId: item.upstreamTaskId, confirm: true
    }))
    if (result.value?.articleId === item.articleId && result.value.publicationVersion === item.publicationVersion) result.value = updated
    ElMessage.info(updated.reason)
    await refresh()
  } catch (failure) { error.value = (failure as Error).message; await refresh() }
  finally { busy.value = false }
}
defineExpose({ show })
</script>
<template>
  <el-dialog v-model="open" :title="history ? '本机固定两人测试记录' : schedule ? '定时邑邑发送：固定两个测试账号' : '邑邑发送：固定两个测试账号'" width="min(700px, 94vw)" :close-on-click-modal="!busy" :close-on-press-escape="!busy" :show-close="!busy">
    <el-alert title="仅本机联调：固定发送给 test-member-a、test-member-b" type="warning" :closable="false" />
    <p>不能选择其他成员或全员。发布不会自动发送；只有明确点击确认才调用真实接口。</p>
    <p>正文仍保存在本机独立库，请在当前电脑微信开发者工具预览；手机不能访问本机服务，消息跳转不作为本次验收。</p>
    <div v-if="!history && schedule && !result" class="fixed-schedule"><label for="fixed-two-send-at">预约发送时间（北京时间）</label><DisabledHint :reason="busy ? '正在提交预约，请等待结果' : ''"><input id="fixed-two-send-at" v-model="scheduledAt" aria-label="固定两账号预约发送时间（北京时间）" type="datetime-local" step="60" :disabled="busy" /></DisabledHint><p>确认后由独立后端保存预约，到点校验后调用上游立即发送，不创建上游预约。关闭页面不影响执行，但本机后端必须保持运行；停机可能延迟。</p></div>
    <p v-if="!history && article"><strong>{{ article.title }}</strong> · 正式版 {{ article.publishedRevision }}</p>
    <el-alert v-if="error" :title="error" type="error" :closable="false" />
    <section v-if="result" aria-label="固定两人测试结果">
      <p>{{ result.reused ? '复用原测试记录，不会再次投递。' : '' }}{{ result.reason }}</p>
      <p v-if="result.scheduledAt">预约发送：{{ dateText(result.scheduledAt) }}（北京时间）</p>
      <p>状态：{{ result.status }}；上游报告成功 {{ result.notifyOk.length }}，失败 {{ result.notifyFail.length }}。</p>
      <p>成功账号：{{ result.notifyOk.join('、') || '待核查' }}；失败账号：{{ result.notifyFail.join('、') || '无明确失败回执' }}</p>
      <p v-if="result.sendMode === 'schedule'">调度归属：{{ result.schedulerOwner === 'independent' ? '独立后端' : '旧上游预约（不自动接管）' }}</p>
      <p v-if="result.startedAt">实际领取：{{ dateText(result.startedAt) }}（北京时间）</p>
      <p>原任务：{{ result.upstreamTaskId || (result.schedulerOwner === 'independent' && result.status === 'scheduled' ? '尚未到点出站，上游未创建任务' : '尚未取得，请查询记录') }}</p>
      <DisabledHint v-if="canCancel(result)" :reason="busy ? '正在处理，请等待结果' : ''"><el-button :disabled="busy" @click="cancelReceipt(result)">取消原预约</el-button></DisabledHint>
    </section>
    <section v-if="history"><p v-if="!records.length">暂无本机测试记录</p><article v-for="item in records" :key="item.articleId + ':' + item.publicationVersion"><strong>{{ item.title }}</strong><p>{{ item.sendMode === 'schedule' ? '预约发送 · ' + dateText(item.scheduledAt) + ' · ' : '' }}{{ item.status }} · {{ item.reason }}</p><p>成功 {{ item.notifyOk.length }} / 失败 {{ item.notifyFail.length }} · {{ item.upstreamTaskId || (item.schedulerOwner === 'independent' && item.status === 'scheduled' ? '上游未创建任务' : '待核查原任务') }}</p><p v-if="item.sendMode === 'schedule'">调度归属：{{ item.schedulerOwner === 'independent' ? '独立后端' : '旧上游预约（不自动接管）' }}</p><DisabledHint v-if="canCancel(item)" :reason="busy ? '正在处理，请等待结果' : ''"><el-button :disabled="busy" @click="cancelReceipt(item)">取消原预约</el-button></DisabledHint></article></section>
    <template #footer><DisabledHint :reason="(busy) ? ('正在提交测试发送，请等待结果；不要重复操作') : ''"><el-button :disabled="busy" @click="open = false">关闭</el-button></DisabledHint><DisabledHint :reason="(busy) ? ('正在提交测试发送，请等待结果；不要重复操作') : ''"><el-button :disabled="busy" @click="refresh">查询原测试记录</el-button></DisabledHint><DisabledHint v-if="!history" :reason="(busy) ? '正在处理，请等待当前操作完成' : (!eligible || !!result) ? (result ? '当前文章版本已有发送尝试，请查询原测试记录，不能重复发送' : eligibleReason || '当前文章尚不满足已发布且无未保存修改的发送条件') : ''"><el-button type="primary" :disabled="!eligible || !!result" :loading="busy" @click="confirm">{{ schedule ? '确认预约向两个测试账号发送' : '确认向两个测试账号发送' }}</el-button></DisabledHint></template>
  </el-dialog>
</template>
<style scoped>p{line-height:1.7;overflow-wrap:anywhere}article{padding:12px 0;border-bottom:1px solid var(--fs-border)}
.fixed-schedule{display:grid;gap:8px;margin:16px 0}.fixed-schedule input{padding:8px;border:1px solid var(--fs-border);border-radius:4px;color:var(--fs-text-1);background:var(--fs-surface)}</style>
