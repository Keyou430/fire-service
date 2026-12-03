<script setup lang="ts">
import AuditLog from '../components/runtime/AuditLog.vue'
import DisabledHint from '../components/common/DisabledHint.vue'
import { onMounted, ref } from 'vue'
import { ElButton, ElMessage, ElTable, ElTableColumn, ElStatistic } from 'element-plus'
import StatusTag from '../components/common/StatusTag.vue'
import { api, type Runtime, type NotificationPage, type AttemptPage } from '../api'
import { dateText } from '../schedule'
import { deliveryLabels, deliveryReason } from '../delivery'
const props = defineProps<{ permissions: string[] }>()
const runtime = ref<Runtime | null>(null), notifications = ref<NotificationPage['items']>([])
const attempts = ref<AttemptPage['items']>([]), selected = ref(''), busy = ref(false)
async function load() {
  busy.value = true
  try { runtime.value = await api<Runtime>('/runtime'); if (props.permissions.includes('fire.weather.review')) notifications.value = (await api<NotificationPage>('/admin-notifications')).items }
  catch (error) { ElMessage.error((error as Error).message) } finally { busy.value = false }
}
async function detail(id: string) { try { attempts.value = (await api<AttemptPage>('/admin-notifications/' + id + '/attempts')).items; selected.value = id } catch (error) { ElMessage.error((error as Error).message) } }
onMounted(load)
</script>
<template>
  <section class="panel"><div class="section-heading"><h1>运行监测</h1><DisabledHint :reason="(busy) ? '正在处理，请等待当前操作完成' : (false) ? ('正在读取运行状态，请稍候') : ''"><el-button :loading="busy" @click="load">刷新状态</el-button></DisabledHint></div>
    <p class="muted">服务时间：{{ dateText(runtime?.serverTime) }}。心跳超过120秒视为陈旧；渠道接受仍需核实实际送达。</p>
    <el-table :data="runtime?.workers || []"><el-table-column label="任务"><template #default="{row}">{{ ({ publication: '预约发布', 'manual-yiyi': '邑邑预约发送', weather: '天气采集', notifications: '管理员通知', maintenance: '临时数据维护' } as Record<string,string>)[row.key] }}</template></el-table-column><el-table-column label="心跳状态"><template #default="{row}"><StatusTag :status="row.status" :label="({ not_started: '尚未启动', recent: '近期有心跳', stale: '心跳陈旧，请核查进程' } as Record<string,string>)[row.status] || row.status" /></template></el-table-column><el-table-column label="最近心跳"><template #default="{row}">{{ dateText(row.heartbeatAt) }}</template></el-table-column><el-table-column label="维护结果"><template #default="{row}"><span v-if="row.lastResult.error" class="runtime-error">任务异常，请维护人员核查</span><span v-else-if="row.key === 'maintenance' && row.lastResult.fileGrants !== undefined">清理到期图片许可 {{ row.lastResult.fileGrants }} 条、列表游标 {{ row.lastResult.newsCursors }} 条</span><span v-else>—</span></template></el-table-column></el-table>
    <h3>本单位发布任务</h3><div class="metric-grid"><el-statistic v-for="(count,key) in runtime?.publicationCounts" :key="key" :title="({ scheduled: '待发布', published: '已发布', cancelled: '已取消', blocked: '待核查' } as Record<string,string>)[key] || key" :value="count" /></div><h3>本单位管理员通知</h3><div class="metric-grid"><el-statistic v-for="(count,key) in runtime?.notificationCounts" :key="key" :title="deliveryLabels[key] || key" :value="count" /></div>
    <p v-if="runtime?.weather">天气实况 {{ runtime.weather.observationStatus }}，预警采集 {{ runtime.weather.alertsStatus }}；最近尝试 {{ dateText(runtime.weather.lastAttemptAt) }}。异常：{{ runtime.weather.observationError || runtime.weather.alertsError || '—' }}</p>
  </section>
  <AuditLog />
  <section v-if="permissions.includes('fire.weather.review')" class="panel"><h2>管理员通知记录</h2><p class="muted">按最新200条展示；此记录用于核查投递，管理员是否在数管实际看到通知须另行验收。失败和未知不会自动重发。</p><el-table :data="notifications"><el-table-column prop="alertId" label="预警编号"/><el-table-column prop="alertRevision" label="预警版本" width="100"/><el-table-column label="状态"><template #default="{row}"><StatusTag :status="row.status" :label="deliveryLabels[row.status] || row.status" /><small class="block muted">{{ deliveryReason(row.reason) }}</small></template></el-table-column><el-table-column label="建立时间"><template #default="{row}">{{ dateText(row.createdAt) }}</template></el-table-column><el-table-column label="核查"><template #default="{row}"><el-button size="small" @click="detail(row.id)">投递详情</el-button></template></el-table-column></el-table></section>
  <section v-if="selected" class="panel"><h2>通知投递详情</h2><p class="muted">{{ selected }} · {{ attempts.length ? '以下为渠道提交尝试' : '尚无出站尝试' }}</p><el-table :data="attempts"><el-table-column prop="attemptNo" label="尝试"/><el-table-column label="状态"><template #default="{row}"><StatusTag :status="row.status" :label="deliveryLabels[row.status] || row.status" /></template></el-table-column><el-table-column prop="recipientCount" label="管理员数"/><el-table-column prop="recipientsVersion" label="接收范围版本"/><el-table-column prop="providerMessageId" label="渠道回执编号"/><el-table-column label="提交时间"><template #default="{row}">{{ dateText(row.startedAt) }}</template></el-table-column></el-table></section>
</template>

<style scoped>.runtime-error{color:var(--fs-danger)}h1{font-size:20px;margin:0}.metric-grid :deep(.el-statistic__head){min-height:36px;font-size:12px;color:var(--fs-text-3)}</style>
