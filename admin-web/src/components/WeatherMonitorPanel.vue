<script setup lang="ts">
import DisabledHint from './common/DisabledHint.vue'
import StatusTag from './common/StatusTag.vue'
import { ref } from 'vue'
import { ElAlert, ElButton, ElDialog, ElForm, ElFormItem, ElMessage, ElMessageBox , ElStatistic } from 'element-plus'
import { api, json, type WeatherMonitor, type WeatherLocationInput } from '../api'
import { locateBuilding } from '../location'
import { dateText } from '../schedule'
const props = defineProps<{ monitor: WeatherMonitor | null; permissions: string[]; loadError: boolean }>()
const emit = defineEmits<{ saved: [] }>()
const dialog = ref(false), locating = ref(false), saving = ref(false)
type LocationDraft = Omit<WeatherLocationInput, 'latitude' | 'longitude'> & { latitude: number | ''; longitude: number | '' }
const draft = ref<LocationDraft>({ revision: 0, label: '', latitude: '', longitude: '', source: 'manual', confirmed: true })
const statusText: Record<string, string> = { disabled: '天气采集已暂停', location_required: '请先确认大厦监测地点', not_connected: '天气接口待配置', pending: '等待后台首次采集', fresh: '数据已更新', stale: '上次数据已陈旧', error: '本次采集失败，上次数据仅供参考' }
const errors: Record<string, string> = { weather_timeout: '外部请求超时', weather_network_failed: '外部网络不可用', weather_rate_limited: '外部服务限流', weather_credentials_rejected: '天气认证未通过', weather_invalid_config: '天气配置不完整或无效', weather_invalid_response: '外部数据未通过格式核验', weather_provider_failed: '外部服务返回异常', weather_stale_response: '返回数据早于已保存数据', weather_collection_failed: '采集未完成' }
function edit() {
  const location = props.monitor?.location
  draft.value = { revision: location?.revision || 0, label: location?.label || '', latitude: location?.latitude ?? '',
    longitude: location?.longitude ?? '', source: 'manual', confirmed: true }
  dialog.value = true
}
function manual() { draft.value.source = 'manual'; delete draft.value.accuracy; delete draft.value.locatedAt }
async function locate() {
  locating.value = true
  try { const value = await locateBuilding(); Object.assign(draft.value, value, { source: 'browser' }); ElMessage.success('已取得候选位置，请核对后保存为大厦固定监测地点') }
  catch (error) { ElMessage.warning((error as Error).message) }
  finally { locating.value = false }
}
async function save() {
  saving.value = true
  try {
    if (!draft.value.label.trim()) throw new Error('请输入可识别的大厦地点名称')
    const { latitude, longitude } = draft.value
    if (typeof latitude !== 'number' || typeof longitude !== 'number' || !Number.isFinite(latitude) || !Number.isFinite(longitude) || Math.abs(latitude) > 90 || Math.abs(longitude) > 180) throw new Error('请取得定位或填写完整有效的WGS84坐标')
    const payload: WeatherLocationInput = { ...draft.value, latitude, longitude }
    await ElMessageBox.confirm('确认将“' + draft.value.label + '”（纬度 ' + draft.value.latitude + '，经度 ' + draft.value.longitude + '）保存为大厦固定监测地点？旧配置尚未发送的预警批准将失效。', '确认监测地点')
    await api('/weather-location', json('PUT', payload))
    dialog.value = false; ElMessage.success('固定监测地点已保存，等待后台采集'); emit('saved')
  } catch (error) { if (error instanceof Error) ElMessage.error(error.message) }
  finally { saving.value = false }
}
</script>
<template>
  <section class="panel">
    <div class="section-heading"><h2>大厦天气监测</h2><DisabledHint v-if="permissions.includes('fire.weather.configure')" :reason="(loadError || !monitor) ? (loadError ? '天气状态加载失败，请先刷新后重试' : '尚未读取到监测配置，请先刷新后重试') : ''"><el-button :disabled="loadError || !monitor" @click="edit">设置监测地点</el-button></DisabledHint></div>
    <el-alert v-if="loadError" title="无法核验最新天气状态；已显示的数据仅供参考，请稍后刷新。" type="warning" :closable="false" />
    <template v-if="monitor">
      <p v-if="monitor.location"><strong>{{ monitor.location.label }}</strong> · 纬度 {{ monitor.location.latitude }}，经度 {{ monitor.location.longitude }}<br><span class="muted">固定监测网格 {{ monitor.location.queryLatitude.toFixed(2) }} / {{ monitor.location.queryLongitude.toFixed(2) }}；{{ monitor.location.confirmedBy }} 于 {{ dateText(monitor.location.confirmedAt) }} 确认。管理员移动不会自动改变监测地点。</span></p>
      <el-alert v-else title="尚未确认大厦监测地点。请有配置权限的管理员在现场定位并核对，或手动输入WGS84坐标。" type="info" :closable="false" />
      <el-alert v-if="monitor.providerStatus !== 'configured' && monitor.providerStatus !== 'connected'" :title="monitor.providerStatus === 'disabled' ? '天气采集尚未启用或已暂停，请在天气预警设置中配置。' : monitor.providerStatus === 'invalid_config' ? '天气服务配置无效，请维护人员在天气预警设置中检查账号与密钥。' : '外部天气账号资料尚未配置，当前不代表无预警。'" type="warning" :closable="false" />
      <p>实况：<StatusTag :status="monitor.observationStatus" :label="statusText[monitor.observationStatus] || monitor.observationStatus" /> <span v-if="monitor.observationError">（{{ errors[monitor.observationError] || '请联系维护人员' }}）</span></p>
      <p>正式预警：<StatusTag :status="monitor.alertsStatus" :label="statusText[monitor.alertsStatus] || monitor.alertsStatus" /> <span v-if="monitor.alertsError">（{{ errors[monitor.alertsError] || '请联系维护人员' }}）</span><br><span class="muted">最近成功查询：{{ dateText(monitor.alertsCheckedAt) }} · 采集间隔 {{ monitor.pollSeconds }} 秒</span></p>
      <div v-if="monitor.observation" class="metric-grid weather-metrics"><div><span class="muted">天气</span><strong class="weather-condition">{{ monitor.observation.condition }}</strong></div><el-statistic title="温度" :value="monitor.observation.temperature" :suffix="monitor.observation.temperatureUnit" /><el-statistic title="相对湿度" :value="monitor.observation.humidity" suffix="%" /><el-statistic title="风速" :value="monitor.observation.windSpeed" :suffix="monitor.observation.windUnit" /></div><p v-if="monitor.observation" class="muted">数据时间：{{ dateText(monitor.observation.observedAt) }}</p>

      <p v-for="text in monitor.observation?.attributions || []" :key="text" class="muted">{{ text }}</p>
    </template>
  </section>
  <el-dialog v-model="dialog" class="weather-location-dialog" title="确认大厦固定监测地点" width="640px" :close-on-click-modal="false" :close-on-press-escape="!locating && !saving" :show-close="!locating && !saving">
    <p>请在大厦现场主动授权定位，并核对坐标。定位仅填入候选位置，确认保存后才用于持续监测。</p>
    <DisabledHint :reason="(locating) ? '正在处理，请等待当前操作完成' : (saving) ? (locating ? '正在获取当前位置，请等待定位完成' : '正在保存监测地点，请等待完成') : ''"><el-button :loading="locating" :disabled="saving" @click="locate">获取当前位置</el-button></DisabledHint>
    <el-form label-position="top" @submit.prevent="save">
      <el-form-item label="监测地点名称"><DisabledHint :reason="(locating || saving) ? (locating ? '正在获取当前位置，请等待定位完成' : '正在保存监测地点，请等待完成') : ''"><input v-model="draft.label" aria-label="监测地点名称" maxlength="100" :disabled="locating || saving" required></DisabledHint></el-form-item>
      <el-form-item label="纬度（WGS84）"><DisabledHint :reason="(locating || saving) ? (locating ? '正在获取当前位置，请等待定位完成' : '正在保存监测地点，请等待完成') : ''"><input v-model.number="draft.latitude" aria-label="监测纬度" type="number" min="-90" max="90" step="0.000001" :disabled="locating || saving" @input="manual" required></DisabledHint></el-form-item>
      <el-form-item label="经度（WGS84）"><DisabledHint :reason="(locating || saving) ? (locating ? '正在获取当前位置，请等待定位完成' : '正在保存监测地点，请等待完成') : ''"><input v-model.number="draft.longitude" aria-label="监测经度" type="number" min="-180" max="180" step="0.000001" :disabled="locating || saving" @input="manual" required></DisabledHint></el-form-item>
      <p v-if="draft.source === 'browser'" class="muted">浏览器报告精度约 {{ Math.round(draft.accuracy || 0) }} 米；采集时间 {{ dateText(draft.locatedAt) }}。请核对是否为大厦所在地。</p>
      <p class="muted">手动输入须使用WGS84坐标，勿直接使用高德/百度偏移坐标。天气查询使用小数点后两位的网格。拒绝授权、定位失败或取消保存，已保存地点均保留。</p>
      <div class="actions"><DisabledHint :reason="(locating || saving) ? (locating ? '正在获取当前位置，请等待定位完成' : '正在保存监测地点，请等待完成') : ''"><el-button :disabled="locating || saving" @click="dialog = false">取消</el-button></DisabledHint><DisabledHint :reason="(saving) ? '正在处理，请等待当前操作完成' : (locating) ? (locating ? '正在获取当前位置，请等待定位完成' : '正在保存监测地点，请等待完成') : ''"><el-button type="primary" native-type="submit" :loading="saving" :disabled="locating">确认保存固定监测地点</el-button></DisabledHint></div>
    </el-form>
  </el-dialog>
</template>

<style scoped>.weather-condition{display:block;font-size:20px;line-height:28px;margin-top:4px}.weather-metrics{margin:12px 0;gap:12px}.weather-metrics>*{padding:12px}</style>
