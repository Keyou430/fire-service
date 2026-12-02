<script setup lang="ts">
import DisabledHint from './common/DisabledHint.vue'
import { computed, ref, shallowRef, onBeforeUnmount } from 'vue'
import { ElAlert, ElButton, ElDialog, ElEmpty } from 'element-plus'
import { api, json, type Article, type YiyiCapabilities, type YiyiMember, type YiyiMemberPage, type YiyiPreview, type YiyiTask, type YiyiTaskPage } from '../api'
import { dateText, minuteInShanghai } from '../schedule'

const props = defineProps<{ article: Article | null; canSend: boolean; showTrigger?: boolean }>()
const open = ref(false), loading = ref(false), checking = ref(false), submitting = ref(false), refreshing = ref(false)
const error = ref(''), capability = shallowRef<YiyiCapabilities | null>(null)
const scope = ref<'selected' | 'all'>('selected'), keyword = ref(''), selected = ref<string[]>([])
const members = shallowRef<YiyiMember[]>([]), nextCursor = ref<string | null>(null), scopeLabel = ref('当前账号的授权范围')
const preview = shallowRef<YiyiPreview | null>(null), result = shallowRef<YiyiTask | null>(null), history = shallowRef<YiyiTask[]>([])
const attempted = ref(false), requestKey = ref(''), sendMode = ref<'immediate' | 'schedule' | 'history'>('immediate'), scheduledAt = ref(''), cancelling = ref(false)
let generation = 0, memberGeneration = 0, previewGeneration = 0
const available = computed(() => capability.value?.available === true && sendMode.value !== 'history' && props.article?.status === 'published' && props.canSend)
const mutating = computed(() => submitting.value || cancelling.value)
const selecting = computed(() => available.value && !mutating.value && !checking.value && !attempted.value)
const canConfirm = computed(() => available.value && !!preview.value?.eligibleCount && !checking.value && !submitting.value && !attempted.value)
const selectionReason = computed(() => !props.canSend ? '当前身份没有邑邑发送权限' : props.article?.status !== 'published' ? '请先发布文章，再选择发送范围' : mutating.value ? '正在提交操作，请勿重复操作' : checking.value ? '正在核对接收范围，请稍候' : attempted.value ? '已提交过本次操作，请查询原任务，不能重复发送' : loading.value ? '正在读取发送能力与成员，请稍候' : capability.value?.reason || '发送能力尚未就绪，请重新打开后核对')
const confirmReason = computed(() => canConfirm.value ? '' : !available.value || checking.value || submitting.value || attempted.value ? selectionReason.value : !preview.value ? '请先点击“核对接收范围”，核验文章版本与接收成员' : '核对范围中没有可发送的已绑定成员')
const labels = { scheduled: '待发送', cancelled: '已取消预约', submitting: '提交中', accepted: '渠道已受理', partial: '部分受理、部分失败', failed: '发送失败', unknown: '结果待核查', blocked: '已阻断，待核查' }

function invalidate() { previewGeneration++; preview.value = null; requestKey.value = '' }
function setScope(value: 'selected' | 'all') { scope.value = value; invalidate() }
function toggle(id: string, checked: boolean) { selected.value = checked ? [...selected.value, id] : selected.value.filter(value => value !== id); invalidate() }
function close() { generation++; memberGeneration++; invalidate(); checking.value = false; loading.value = false; refreshing.value = false; cancelling.value = false; open.value = false }
onBeforeUnmount(() => { generation++; memberGeneration++; previewGeneration++ })

async function loadMembers(append = false) {
  const token = ++memberGeneration, current = generation
  loading.value = true; error.value = ''; invalidate()
  try {
    const params = new URLSearchParams({ keyword: keyword.value.trim(), limit: '20' })
    if (append && nextCursor.value) params.set('cursor', nextCursor.value)
    const page = await api<YiyiMemberPage>('/manual-yiyi/members?' + params)
    if (token !== memberGeneration || current !== generation || !open.value) return
    members.value = append ? [...members.value, ...page.items.filter(item => !members.value.some(old => old.id === item.id))] : page.items
    nextCursor.value = page.hasMore ? page.nextCursor ?? null : null; scopeLabel.value = page.scopeLabel
  } catch (failure) { if (token === memberGeneration && current === generation) error.value = (failure as Error).message }
  finally { if (token === memberGeneration) loading.value = false }
}
async function loadHistory() {
  const current = generation
  const page = await api<YiyiTaskPage>(sendMode.value === 'history' ? '/manual-yiyi/tasks' : '/articles/' + props.article?.id + '/yiyi/tasks')
  if (current !== generation || !open.value) return
  history.value = page.items
}
async function show(mode: 'immediate' | 'schedule' | 'history') {
  if (!props.canSend || mode !== 'history' && props.article?.status !== 'published') return
  const current = ++generation
  open.value = true; error.value = ''; attempted.value = false; result.value = null; history.value = []
  sendMode.value = mode; scheduledAt.value = ''
  scope.value = 'selected'; selected.value = []; members.value = []; keyword.value = ''; nextCursor.value = null; invalidate()
  capability.value = null; loading.value = true
  try {
    if (mode === 'history') { attempted.value = true; await loadHistory(); return }
    const value = await api<YiyiCapabilities>('/manual-yiyi/capabilities')
    if (current !== generation || !open.value) return
    capability.value = value
    await Promise.all([...(value.available ? [loadMembers()] : []), ...(props.canSend ? [loadHistory()] : [])])
  } catch (failure) { if (current === generation) error.value = (failure as Error).message }
  finally { if (current === generation) loading.value = false }
}
async function check() {
  if (!selecting.value || !props.article) return
  invalidate(); const token = previewGeneration, current = generation
  checking.value = true; error.value = ''
  try {
    const value = await api<YiyiPreview>('/articles/' + props.article.id + '/yiyi/previews', json('POST', {
      publishedRevision: props.article.publishedRevision, publicationVersion: props.article.publicationVersion,
      scope: scope.value, memberIds: scope.value === 'selected' ? selected.value : [],
      scheduledAt: sendMode.value === 'schedule' ? minuteInShanghai(scheduledAt.value) : null
    }))
    if (token !== previewGeneration || current !== generation || !open.value) return
    preview.value = value; requestKey.value = crypto.randomUUID()
  } catch (failure) { if (token === previewGeneration && current === generation) error.value = (failure as Error).message }
  finally { if (current === generation) checking.value = false }
}
async function confirm() {
  if (!canConfirm.value || !preview.value) return
  if (sendMode.value === 'schedule') {
    try { minuteInShanghai(scheduledAt.value) } catch (failure) { invalidate(); error.value = (failure as Error).message; return }
  }
  const current = generation
  attempted.value = true; submitting.value = true; error.value = ''
  const controller = new AbortController(), timeout = setTimeout(() => controller.abort(), 35000)
  try {
    const value = await api<YiyiTask>('/manual-yiyi/previews/' + preview.value.id + '/confirm', { ...json('POST', { requestKey: requestKey.value, confirm: true }), signal: controller.signal })
    if (current !== generation) return
    result.value = value; await loadHistory()
  } catch (failure) {
    if (current === generation) error.value = (failure as Error).message + '。本页不会再次提交；若响应中断，请查询原任务，核实是否已受理。'
  } finally { clearTimeout(timeout); if (current === generation) submitting.value = false }
}
async function refresh() {
  if (refreshing.value || mutating.value) return
  const current = generation
  refreshing.value = true; error.value = ''
  try {
    if (result.value) {
      const value = await api<YiyiTask>('/manual-yiyi/tasks/' + result.value.id + '/refresh', json('POST', {}))
      if (current !== generation) return
      result.value = value
    }
    await loadHistory()
  } catch (failure) { if (current === generation) error.value = (failure as Error).message }
  finally { if (current === generation) refreshing.value = false }
}
async function cancelSchedule() {
  if (mutating.value || refreshing.value || result.value?.status !== 'scheduled') return
  const current = generation
  cancelling.value = true; error.value = ''
  try {
    const value = await api<YiyiTask>('/manual-yiyi/tasks/' + result.value.id + '/cancel', json('POST', {}))
    if (current !== generation) return
    result.value = value; await loadHistory()
  } catch (failure) { if (current === generation) error.value = (failure as Error).message + '；请查询原任务核对当前状态' }
  finally { if (current === generation) cancelling.value = false }
}
function viewTask(item: YiyiTask) { result.value = item; attempted.value = true; invalidate() }
defineExpose({ show })
</script>
<template>
  <DisabledHint v-if="showTrigger !== false" :reason="(article?.status !== 'published') ? ('请先选择已发布文章，再进行邑邑发送') : ''"><el-button :disabled="article?.status !== 'published'" @click="show('immediate')">邑邑发送</el-button></DisabledHint>
  <DisabledHint v-if="showTrigger !== false" :reason="(article?.status !== 'published') ? ('请先选择已发布文章，再进行邑邑发送') : ''"><el-button :disabled="article?.status !== 'published'" @click="show('schedule')">预约发送</el-button></DisabledHint>
  <el-dialog :model-value="open" :title="sendMode === 'history' ? '发送记录' : sendMode === 'schedule' ? '预约发送' : '邑邑发送'" width="min(960px, 94vw)" :close-on-click-modal="!mutating" :close-on-press-escape="!mutating" :show-close="!mutating" @update:model-value="value => { if (!value && !mutating) close() }">
    <div class="yiyi-send">
      <p v-if="sendMode !== 'history' && article"><strong>{{ article.title }}</strong> · 正式版 {{ article.publishedRevision }}</p><p v-else class="muted">本人最近发送记录，包含已撤回文章；查看记录不会读取草稿正文或再次发送。</p>
      <p v-if="sendMode !== 'history'" class="muted">发布和预约发布不会自动建立发送任务。立即发送须点击“确认发送”；预约发送须点击“确认预约”，到点由后端执行。未绑定邑邑的成员会跳过。</p>
      <el-alert v-if="capability && !capability.available" :title="capability.reason" type="warning" :closable="false" />
      <el-alert v-if="error" :title="error" type="error" :closable="false" role="alert" />
      <div class="yiyi-columns" :class="{ 'is-unavailable': !available }"><section v-if="available" class="yiyi-scope" aria-label="接收范围">
        <div v-if="sendMode === 'schedule' && !attempted" class="yiyi-time">
          <label for="yiyi-send-at">预约发送时间（北京时间）</label>
          <DisabledHint :reason="(!selecting) ? (selectionReason) : ''"><input id="yiyi-send-at" v-model="scheduledAt" type="datetime-local" step="60" :disabled="!selecting" @input="invalidate"></DisabledHint>
          <p class="muted">精确到分钟。到点按本次确认范围重新校验；文章、权限或成员范围变化时阻断。服务轮询可能略晚于预约时间。</p>
        </div>
        <DisabledHint :reason="(!selecting) ? (selectionReason) : ''" block><fieldset :disabled="!selecting"><legend>接收范围</legend>
          <label><input type="radio" name="yiyi-scope" :checked="scope === 'selected'" @change="setScope('selected')">指定成员</label>
          <label><input type="radio" name="yiyi-scope" :checked="scope === 'all'" @change="setScope('all')">全部人员</label>
        </fieldset></DisabledHint>
        <p class="muted">{{ scopeLabel }}；全部人员由后端按当前授权范围核定。</p>
        <template v-if="scope === 'selected' && !attempted">
          <form class="yiyi-search" @submit.prevent="loadMembers(false)"><label for="yiyi-member-search">搜索成员</label><DisabledHint :reason="(!selecting) ? (selectionReason) : ''"><input id="yiyi-member-search" v-model="keyword" :disabled="!selecting" maxlength="100" @input="invalidate"></DisabledHint><DisabledHint :reason="(loading) ? '正在处理，请等待当前操作完成' : (!selecting) ? (selectionReason) : ''"><el-button native-type="submit" :disabled="!selecting" :loading="loading">搜索</el-button></DisabledHint></form>
          <p>已选择 {{ selected.length }} 位成员</p>
          <div class="yiyi-members" aria-label="可选成员">
            <label v-for="member in members" :key="member.id"><DisabledHint :reason="(!selecting || !member.active) ? (!member.active ? '该成员已停用，不可选择' : selectionReason) : ''"><input type="checkbox" :checked="selected.includes(member.id)" :disabled="!selecting || !member.active" @change="toggle(member.id, ($event.target as HTMLInputElement).checked)"></DisabledHint><span>{{ member.name }}<small>{{ member.organization }} · {{ member.bound ? '已绑定邑邑' : '未绑定，将跳过' }}</small></span></label>
            <el-empty v-if="!loading && !members.length" description="未找到授权范围内的成员" />
          </div>
          <DisabledHint v-if="nextCursor" :reason="(loading) ? '正在处理，请等待当前操作完成' : (!selecting) ? (selectionReason) : ''"><el-button :disabled="!selecting" :loading="loading" @click="loadMembers(true)">加载更多成员</el-button></DisabledHint>
        </template>
</section><section class="yiyi-check" aria-label="发送核对单"><div v-if="available" class="yiyi-local"><h3>本地汇总</h3><p>{{ scope === 'all' ? '全部人员（以服务端核对为准）' : '已选 ' + selected.length + ' 人' }}</p><p>{{ sendMode === 'schedule' ? '预约时间：' + (scheduledAt || '尚未选择') + '（北京时间）' : '立即发送' }}</p><p class="muted">本地汇总不会自动调用核对接口，请手动核对接收范围。</p></div><template v-if="available">        <DisabledHint v-if="!attempted" :reason="(checking) ? '正在处理，请等待当前操作完成' : (!selecting || (scope === 'selected' && !selected.length)) ? (!selecting ? selectionReason : '请先选择至少一位接收成员，再核对范围') : ''"><el-button :disabled="!selecting || (scope === 'selected' && !selected.length)" :loading="checking" @click="check">核对接收范围</el-button></DisabledHint>
        <section v-if="preview && !attempted" class="yiyi-review" aria-label="发送前核对">
          <p>文章：{{ preview.title }} · 正式版 {{ preview.publishedRevision }}</p><p>范围：{{ preview.scopeLabel }}</p>
          <p>{{ preview.scheduledAt ? '预约发送：' + dateText(preview.scheduledAt) + '（北京时间）' : '立即发送' }}</p>
          <p>总计 {{ preview.totalCount }} 人；可发送 {{ preview.eligibleCount }} 人；未绑定 {{ preview.unboundCount }} 人（跳过）</p>
          <p class="muted">核对有效至 {{ dateText(preview.expiresAt) }}，确认时会再次检查文章与范围。</p>
        </section>
        <DisabledHint v-if="!attempted || submitting" :reason="(submitting) ? '正在处理，请等待当前操作完成' : (!canConfirm) ? (confirmReason) : ''"><el-button type="primary" :disabled="!canConfirm" :loading="submitting" @click="confirm">{{ sendMode === 'schedule' ? '确认预约' : '确认发送' }}</el-button></DisabledHint>
</template>
        <section v-if="result" class="yiyi-review" aria-label="发送结果" aria-live="polite">
          <h3>{{ labels[result.status] }}</h3><p>任务：{{ result.id }}</p><p>{{ result.title }} · 正式版 {{ result.publishedRevision }} · {{ result.scopeLabel }}</p>
          <p v-if="result.scheduledAt">预约时间：{{ dateText(result.scheduledAt) }}（北京时间）</p>
          <p v-if="result.startedAt">实际开始：{{ dateText(result.startedAt) }}（北京时间）</p>
          <p v-if="result.status === 'scheduled' || result.status === 'cancelled'">总计 {{ result.totalCount }} 人；可发送 {{ result.eligibleCount }} 人；未绑定 {{ result.unboundCount }} 人（跳过）</p>
          <p v-if="result.status === 'scheduled'">预约已保存，尚未发送；关闭页面后仍由后端到点执行。</p>
          <p v-else-if="result.status === 'cancelled'">预约已取消，不会执行发送。</p>
          <p v-else>渠道受理 {{ result.acceptedCount }} 人；失败 {{ result.failedCount }} 人；待核查 {{ result.unknownCount }} 人；未绑定跳过 {{ result.unboundCount }} 人</p>
          <p v-if="result.reason">{{ result.reason }}</p><p class="muted">渠道受理不代表成员已收到或已读。查询不会重新发送。</p>
        </section>
        <div v-if="canSend" class="actions"><DisabledHint :reason="(refreshing) ? '正在处理，请等待当前操作完成' : (mutating) ? (mutating ? '正在提交或取消发送，请等待结果，不要重复操作' : '正在查询原任务，请稍候') : ''"><el-button :loading="refreshing" :disabled="mutating" @click="refresh">查询原任务</el-button></DisabledHint><DisabledHint v-if="result?.status === 'scheduled'" :reason="(cancelling) ? '正在处理，请等待当前操作完成' : (mutating || refreshing) ? (mutating ? '正在提交或取消发送，请等待结果，不要重复操作' : '正在查询原任务，请稍候') : ''"><el-button :disabled="mutating || refreshing" :loading="cancelling" @click="cancelSchedule">取消预约发送</el-button></DisabledHint></div>
        <section v-if="history.length"><h3>本人最近发送记录</h3><ul class="yiyi-history"><li v-for="item in history" :key="item.id"><DisabledHint :reason="(mutating || refreshing) ? (mutating ? '正在提交或取消发送，请等待结果，不要重复操作' : '正在查询原任务，请稍候') : ''"><button type="button" :disabled="mutating || refreshing" @click="viewTask(item)">{{ sendMode === 'history' ? item.title + ' · ' : '' }}{{ labels[item.status] }} · 正式版 {{ item.publishedRevision }} · {{ item.scopeLabel }} · {{ item.scheduledAt ? '预约：' + dateText(item.scheduledAt) : dateText(item.createdAt) }}</button></DisabledHint></li></ul></section>
</section></div>
      <el-empty v-if="sendMode === 'history' && !loading && !history.length && !error" description="暂无本人发送记录" :image-size="64" /><p v-if="loading && !capability" role="status">{{ sendMode === 'history' ? '正在读取发送记录…' : '正在核对发送能力…' }}</p>
    </div>
    <template #footer><DisabledHint :reason="(mutating) ? (mutating ? '正在提交或取消发送，请等待结果，不要重复操作' : '正在查询原任务，请稍候') : ''"><el-button :disabled="mutating" @click="close">{{ attempted ? '关闭' : '取消' }}</el-button></DisabledHint></template>
  </el-dialog>
</template>
<style scoped>
.yiyi-send{display:grid;gap:12px;container-type:inline-size}.yiyi-send p,.yiyi-send h3{margin:0;overflow-wrap:anywhere}.yiyi-columns{display:grid;grid-template-columns:minmax(0,1.1fr) minmax(0,1fr);gap:24px}.yiyi-scope,.yiyi-check{display:flex;flex-direction:column;gap:12px;min-width:0}.yiyi-check{padding:16px;background:var(--fs-surface-sunken);border:1px solid var(--fs-border);border-radius:8px}.yiyi-columns.is-unavailable{grid-template-columns:1fr}.yiyi-send fieldset{display:flex;gap:24px;border:1px solid var(--fs-border);border-radius:6px;padding:12px}.yiyi-send legend{padding:0 4px}.yiyi-search{display:flex;align-items:center;gap:8px;flex-wrap:wrap}.yiyi-search input{min-width:0;flex:1}.yiyi-send input:not([type=radio]):not([type=checkbox]){padding:8px;border:1px solid var(--fs-border-strong);border-radius:6px;background:var(--fs-surface);max-width:100%;color:var(--fs-text-1)}.yiyi-members{max-height:50vh;overflow:auto;border:1px solid var(--fs-border);border-radius:6px}.yiyi-members label{display:flex;align-items:center;gap:10px;padding:10px}.yiyi-members label:hover{background:var(--fs-surface-hover)}.yiyi-members small{display:block;color:var(--fs-text-3)}.yiyi-time,.yiyi-local,.yiyi-review{display:grid;gap:8px}.yiyi-local{padding-bottom:12px;border-bottom:1px solid var(--fs-border)}.yiyi-review{padding:14px;background:var(--fs-surface);border:1px solid var(--fs-border);border-radius:6px}.yiyi-history{list-style:none;padding:0;max-height:160px;overflow:auto}.yiyi-history button{text-align:left;padding:10px;width:100%;border:1px solid var(--fs-border);background:var(--fs-surface);border-radius:4px;color:var(--fs-text-1)}.yiyi-check .actions{margin-top:0}.yiyi-check .el-button+.el-button{margin-left:0}@container(max-width:760px){.yiyi-columns{grid-template-columns:1fr;gap:16px}}@media(max-width:700px){.yiyi-columns{grid-template-columns:1fr}.yiyi-send fieldset{gap:12px}}
</style>
