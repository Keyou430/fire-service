<script setup lang="ts">
import DisabledHint from '../components/common/DisabledHint.vue'
import { computed, ref, onMounted, defineAsyncComponent } from 'vue'
import SplitPane from '../components/layout/SplitPane.vue'
import AlertDetail from '../components/weather/AlertDetail.vue'
import StatusTag from '../components/common/StatusTag.vue'
import WeatherMonitorPanel from '../components/WeatherMonitorPanel.vue'
import { ElAlert, ElButton, ElDrawer, ElEmpty, ElMessage, ElTable, ElTableColumn } from 'element-plus'
import { api, json, type AlertPage, type DecisionInput, type DecisionView, type WeatherMonitor } from '../api'
import { dateText } from '../schedule'
const WeatherSettingsPanel = defineAsyncComponent(() => import('../components/WeatherSettingsPanel.vue'))
const props = defineProps<{ permissions: string[] }>()
const emit = defineEmits<{ 'open-article': [id: string] }>()
const data = ref<AlertPage>({ items: [], externalWeather: 'not_connected', shuguanNotifications: 'not_connected' })
const selected = ref<AlertPage['items'][number] | null>(null), dialog = ref(false), busy = ref(false)
const monitor = ref<WeatherMonitor | null>(null), monitorLoadError = ref(false)
const workspaceWidth = ref(1280), refreshing = ref(false), loadError = ref('')
const narrow = computed(() => workspaceWidth.value < 960)
async function load() {
  refreshing.value = true; loadError.value = ''
  const [alerts, weather] = await Promise.allSettled([api<AlertPage>('/weather-alerts'), api<WeatherMonitor>('/weather-monitor')])
  if (alerts.status === 'fulfilled') data.value = alerts.value
  else { loadError.value = (alerts.reason as Error).message; ElMessage.error(loadError.value) }
  monitorLoadError.value = weather.status === 'rejected'
  if (weather.status === 'fulfilled') monitor.value = weather.value
  else ElMessage.error((weather.reason as Error).message)
  refreshing.value = false
}
function choose(item: AlertPage['items'][number]) { if (busy.value) return; selected.value = item; dialog.value = true }
async function decide(action: 'ignore' | 'defer') {
  if (!selected.value || busy.value) return
  busy.value = true
  try {
    const payload: DecisionInput = { revision: selected.value.revision, action }
    await api<DecisionView>('/weather-alerts/' + selected.value.id + '/decisions', json('POST', payload))
    ElMessage.success('处理决定已保存'); dialog.value = false; await load()
  } catch (error) { ElMessage.error((error as Error).message) } finally { busy.value = false }
}
async function generateDraft() {
  if (!selected.value || busy.value || !props.permissions.includes('fire.content.edit')) return
  busy.value = true
  try {
    const result = await api<{ article: { id: string }; created: boolean }>('/weather-alerts/' + selected.value.id + '/article-draft', json('POST', { revision: selected.value.revision }))
    ElMessage.success(result.created ? '已生成草稿，请核对并补充本单位提醒' : '该来源版本已有内容，已定位原记录')
    emit('open-article', result.article.id)
  } catch (error) { ElMessage.error((error as Error).message) } finally { busy.value = false }
}
onMounted(load)
</script>
<template><div class="weather-workspace"><header class="page-header"><div><h1>天气预警处理</h1><p class="muted">天气数据仅作风险辅助。可生成资讯草稿，人工复核、关联固定宣导后发布；不会自动发送。</p></div><div class="page-actions"><WeatherSettingsPanel :permissions="props.permissions" @saved="load" /><DisabledHint :reason="(refreshing) ? '正在处理，请等待当前操作完成' : (busy) ? ('正在处理当前操作，请稍候再试') : ''"><el-button :loading="refreshing" :disabled="busy" @click="load">刷新</el-button></DisabledHint></div></header><div class="weather-summary"><WeatherMonitorPanel :monitor="monitor" :permissions="props.permissions" :load-error="monitorLoadError" @saved="load" /></div><el-alert v-if="data.shuguanNotifications !== 'connected'" title="数管管理员通知接口待接入，后台列表不等于数管已收到通知。" type="info" :closable="false" /><el-alert v-if="loadError" :title="loadError" type="error" :closable="false" /><div class="weather-split"><SplitPane storage-key="fire-admin:split:weather" :default-ratio=".6" :min-start="480" :min-end="360" :fullscreen="false" start-only-on-narrow start-label="预警列表" end-label="预警详情" @width="workspaceWidth = $event"><template #start><section class="alert-table-wrap" aria-label="预警列表"><el-table :data="data.items" row-key="id" highlight-current-row :current-row-key="selected?.id" @row-click="choose"><el-table-column prop="title" label="预警" min-width="150" /><el-table-column prop="category" label="类别" width="90" /><el-table-column prop="region" label="监测地点" min-width="110" /><el-table-column label="有效至" min-width="150"><template #default="{row}">{{ dateText(row.expiresAt) }}</template></el-table-column><el-table-column label="状态" width="100"><template #default="{row}"><StatusTag :status="row.status" /></template></el-table-column><el-table-column label="处理" width="130" fixed="right"><template #default="{row}"><DisabledHint :reason="(busy) ? ('正在处理当前操作，请稍候再试') : ''"><el-button :disabled="busy" @click.stop="choose(row as AlertPage['items'][number])">查看并决定</el-button></DisabledHint></template></el-table-column></el-table><el-empty v-if="!data.items.length" :description="refreshing ? '正在加载预警…' : '暂无匹配消防关注类别的预警历史，请结合上方采集状态判断'" /></section></template><template #end><AlertDetail :alert="selected" :busy="busy" :can-generate="props.permissions.includes('fire.content.edit')" @generate="generateDraft" @decide="decide" /></template></SplitPane></div><el-drawer :model-value="narrow && dialog" title="预警处理决定" size="min(480px, 100vw)" :close-on-click-modal="!busy" :close-on-press-escape="!busy" :show-close="!busy" @update:model-value="value => { if (!busy) dialog = value }"><AlertDetail :alert="selected" :busy="busy" :can-generate="props.permissions.includes('fire.content.edit')" @generate="generateDraft" @decide="decide" /></el-drawer></div></template>
<style scoped>.weather-workspace{display:flex;flex-direction:column;height:100%;min-height:0;overflow:auto}.weather-workspace>.page-header{flex:none}.weather-summary{max-height:360px;overflow:auto;flex:none;margin-bottom:12px}.weather-summary :deep(.panel){margin-bottom:0;padding:16px}.weather-split{flex:1;min-height:360px}.alert-table-wrap{height:100%;overflow:auto;border:1px solid var(--fs-border);border-radius:8px;background:var(--fs-surface)}.weather-workspace>.el-alert{flex:none;margin-bottom:8px}.weather-summary :deep(p){margin:8px 0}.weather-summary :deep(.section-heading){margin-bottom:8px}@media(max-width:700px){.weather-workspace{height:auto}.weather-summary{max-height:none}.weather-split{min-height:600px}}</style>
