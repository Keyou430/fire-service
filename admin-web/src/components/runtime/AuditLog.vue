<script setup lang="ts">
import { onMounted, reactive, ref } from 'vue'
import { ElButton, ElAlert } from 'element-plus'
import { api, type AuditPage } from '../../api'
const auditTimeFormatter = new Intl.DateTimeFormat('zh-CN', { timeZone: 'Asia/Shanghai', dateStyle: 'medium', timeStyle: 'medium' })
const rows = ref<AuditPage['items']>([]), busy = ref(false), error = ref(''), loaded = ref(false)
const nextCursor = ref<string | null>(null)
const filters = reactive({ action: '', actor: '', target: '', since: '', until: '' })
let applied = new URLSearchParams()
const labels: Record<string, string> = {
  'article.create': '创建草稿', 'article.save': '保存草稿', 'article.publish': '立即发布', 'article.withdraw_to_draft': '撤回到草稿',
  'article.schedule': '预约发布', 'article.cancel_publication': '取消预约', 'article.scheduled_publish': '预约生效',
  'article.image': '上传图片', 'article.video': '上传视频', 'article.notices.update': '关联固定宣导',
  'floor.upload': '上传图纸', 'floor.activate': '切换当前图',
  'weather.article_draft': '从预警生成草稿', 'weather.location.confirm': '确认监测地点', 'weather.settings.update': '更新天气设置',
  'weather.credentials.replace': '更换天气凭据', 'weather.credentials.update': '更新天气凭据',
  'weather.confirm': '确认天气预警', 'weather.ignore': '忽略天气预警',
  'manual_yiyi.preview': '预览发送范围', 'manual_yiyi.confirm': '确认发送', 'manual_yiyi.result': '记录发送结果',
  'manual_yiyi.schedule': '预约发送', 'manual_yiyi.cancel': '取消预约发送', 'manual_yiyi.block': '阻止发送', 'manual_yiyi.start_scheduled': '启动预约发送'
}
function timeParam(value: string) {
  if (!value) return ''
  const time = new Date(value + ':00+08:00')
  if (!Number.isFinite(time.getTime()) || new Date(time.getTime() + 8 * 3600_000).toISOString().slice(0,16) !== value) throw new Error('请填写有效的北京时间')
  return time.toISOString()
}
async function load(append = false) {
  if (busy.value) return
  error.value = ''
  try {
    if (!append) {
      const params = new URLSearchParams()
      for (const key of ['action','actor','target'] as const) if (filters[key].trim()) params.set(key, filters[key].trim())
      const since = timeParam(filters.since), until = timeParam(filters.until)
      if (since && until && since > until) throw new Error('开始时间不能晚于结束时间')
      if (since) params.set('since', since)
      if (until) params.set('until', until)
      applied = params
    }
    const params = new URLSearchParams(applied)
    params.set('pageSize', '50')
    if (append && nextCursor.value) params.set('cursor', nextCursor.value)
    busy.value = true
    const page = await api<AuditPage>('/audit-logs?' + params)
    rows.value = append ? [...rows.value, ...page.items] : page.items
    nextCursor.value = page.hasMore ? page.nextCursor || null : null
    loaded.value = true
  } catch (failure) { error.value = (failure as Error).message }
  finally { busy.value = false }
}
function reset() { Object.assign(filters, { action: '', actor: '', target: '', since: '', until: '' }); void load() }
onMounted(() => { void load() })
</script>
<template>
  <section class="panel audit-log" aria-label="操作审计日志">
    <div class="section-heading"><h2>操作审计日志</h2><span class="muted">已加载 {{ rows.length }} 条</span></div>
    <p class="muted">仅显示本单位、当前权限范围内已提交成功的操作。时间为北京时间；失败请求不等于操作成功，请用报错中的请求编号联系维护人员。</p>
    <form class="audit-filters" @submit.prevent="load()">
      <label>操作类型<select v-model="filters.action" aria-label="日志操作类型"><option value="">全部操作</option><option v-for="(text, key) in labels" :key="key" :value="key">{{ text }}</option></select></label>
      <label>操作人<input v-model="filters.actor" aria-label="日志操作人" maxlength="128" placeholder="完整操作人标识"></label>
      <label>对象ID<input v-model="filters.target" aria-label="日志对象ID" maxlength="128" placeholder="完整对象ID"></label>
      <label>开始时间<input v-model="filters.since" aria-label="日志开始时间" type="datetime-local"></label>
      <label>结束时间<input v-model="filters.until" aria-label="日志结束时间" type="datetime-local"></label>
      <div class="audit-actions"><el-button native-type="submit" type="primary" :loading="busy">查询日志</el-button><el-button :disabled="busy" @click="reset">重置筛选</el-button></div>
    </form>
    <el-alert v-if="error" :title="'日志查询失败：' + error" type="error" :closable="false" show-icon />
    <p v-if="busy" role="status">正在查询日志…</p>
    <div class="audit-table" role="region" aria-label="审计记录列表" tabindex="0">
      <table><thead><tr><th scope="col">操作时间（北京时间）</th><th scope="col">操作人</th><th scope="col">操作</th><th scope="col">对象ID</th></tr></thead>
        <tbody><tr v-for="row in rows" :key="row.id"><td>{{ auditTimeFormatter.format(new Date(row.createdAt)) }}</td><td>{{ row.actor }}</td><td>{{ labels[row.action] || row.action }}<small>{{ row.action }}</small></td><td>{{ row.target }}</td></tr></tbody>
      </table>
      <p v-if="loaded && !rows.length && !busy && !error" class="audit-empty">当前条件下暂无操作记录</p>
    </div>
    <el-button v-if="nextCursor" :loading="busy" :disabled="busy || !!error" @click="load(true)">加载更早记录</el-button>
    <p class="muted">操作人为身份标识，测试会话标识不等同于真实姓名。审计记录不可在此删除或修改；不包含正文、令牌或密钥，历史记录不补造请求编号。</p>
  </section>
</template>
<style scoped>
.audit-log{display:grid;gap:12px}.audit-log h2,.audit-log p{margin:0}.audit-filters{display:grid;grid-template-columns:repeat(auto-fit,minmax(180px,1fr));gap:12px}.audit-filters label{display:grid;gap:6px;font-size:12px;color:var(--fs-text-2)}.audit-filters input,.audit-filters select{min-width:0;width:100%;height:36px;padding:6px 10px;border:1px solid var(--fs-border);border-radius:6px;background:var(--fs-surface);color:var(--fs-text-1)}.audit-actions{display:flex;align-items:end;gap:8px}.audit-actions :deep(.el-button+.el-button){margin-left:0}.audit-table{overflow-x:auto}table{width:100%;border-collapse:collapse;text-align:left;font-size:13px}th,td{padding:12px;border-bottom:1px solid var(--fs-border);overflow-wrap:anywhere}th{white-space:nowrap;background:var(--fs-surface-sunken)}td{min-width:150px;max-width:300px;vertical-align:top}small{display:block;color:var(--fs-text-3);margin-top:4px}.audit-empty{padding:24px;color:var(--fs-text-3)}
</style>
