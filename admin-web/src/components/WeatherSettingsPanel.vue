<script setup lang="ts">
import DisabledHint from './common/DisabledHint.vue'
import { computed, ref } from 'vue'
import { ElAlert, ElButton, ElDialog, ElForm, ElFormItem, ElMessage, ElMessageBox, ElOption, ElSelect, ElSwitch } from 'element-plus'
import { api, json, type WeatherSettings, type WeatherSettingsInput, type WeatherCredentials, type WeatherCredentialsInput } from '../api'
import { dateText } from '../schedule'
const props = defineProps<{ permissions: string[] }>()
const emit = defineEmits<{ saved: [] }>()
const canConfigure = computed(() => props.permissions.includes('fire.weather.configure'))
const canManageCredentials = computed(() => props.permissions.includes('fire.weather.credentials.manage'))
const dialog = ref(false), loading = ref(false), saving = ref(false), readingKey = ref(false)
const policy = ref<WeatherSettings | null>(null), credentials = ref<WeatherCredentials | null>(null)
const policyDraft = ref<WeatherSettingsInput>({ revision: 0, enabled: false, pollSeconds: 300, freshSeconds: 900, eventCodes: [] })
const credentialsDraft = ref({ apiHost: '', credentialId: '', developerId: '', projectId: '' })
const authType = ref<'jwt' | 'api_key'>('jwt'), apiKey = ref('')
const fileInput = ref<HTMLInputElement | null>(null), privateKey = ref(''), keyFileName = ref('')
let keyReadVersion = 0
const categories = [ { code: '1025', label: '森林火险' }, { code: '1026', label: '草原火险' },
  { code: '1041', label: '森林（草原）火险' }, { code: '1077', label: '森林火险气象风险' }, { code: '1084', label: '森林（草原）火灾气象风险' } ]
function clearPrivateKey() { apiKey.value = ''; keyReadVersion++; privateKey.value = ''; keyFileName.value = ''; readingKey.value = false; if (fileInput.value) fileInput.value.value = '' }
async function open() {
  clearPrivateKey(); policy.value = null; credentials.value = null; loading.value = true; dialog.value = true
  const results = await Promise.allSettled([
    canConfigure.value ? api<WeatherSettings>('/weather-settings') : Promise.resolve(null),
    canManageCredentials.value ? api<WeatherCredentials>('/weather-credentials') : Promise.resolve(null)
  ])
  if (results[0].status === 'fulfilled') { policy.value = results[0].value; if (policy.value) policyDraft.value = { revision: policy.value.revision, enabled: policy.value.enabled, pollSeconds: policy.value.pollSeconds, freshSeconds: policy.value.freshSeconds, eventCodes: [...policy.value.eventCodes] } }
  else ElMessage.error((results[0].reason as Error).message)
  if (results[1].status === 'fulfilled') { credentials.value = results[1].value; if (credentials.value) { authType.value = credentials.value.authType; credentialsDraft.value = { apiHost: credentials.value.apiHost, credentialId: credentials.value.credentialId, developerId: credentials.value.developerId, projectId: credentials.value.projectId } } }
  else ElMessage.error((results[1].reason as Error).message)
  loading.value = false
}
async function readKey(event: Event) {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0]
  clearPrivateKey()
  if (!file) return
  const version = keyReadVersion
  readingKey.value = true
  try {
    if (file.size > 4096) throw new Error('私钥文件不能超过4KB')
    const text = await file.text()
    if (version !== keyReadVersion || !dialog.value) return
    if (!text.trim()) throw new Error('私钥文件为空')
    privateKey.value = text; keyFileName.value = file.name
  } catch (error) { if (version === keyReadVersion) { clearPrivateKey(); ElMessage.error((error as Error).message) } }
  finally { if (version === keyReadVersion) readingKey.value = false }
}
async function savePolicy() {
  if (!policy.value) return
  saving.value = true
  try {
    if (!Number.isInteger(policyDraft.value.pollSeconds) || policyDraft.value.pollSeconds < 60 || policyDraft.value.pollSeconds > 3600) throw new Error('采集间隔须为60至3600秒的整数')
    if (!Number.isInteger(policyDraft.value.freshSeconds) || policyDraft.value.freshSeconds < policyDraft.value.pollSeconds * 2 || policyDraft.value.freshSeconds > 10800) throw new Error('陈旧时限须为采集间隔的至少两倍，最多10800秒')
    if (!policyDraft.value.eventCodes.length || policyDraft.value.eventCodes.some(code => !/^[0-9]{4}$/.test(code))) throw new Error('请至少选择一个有效的四位官方事件代码')
    await ElMessageBox.confirm('保存后将按新配置重新采集，并阻断旧配置尚未发送的预警批准任务。确认保存？', '保存天气预警设置')
    policy.value = await api<WeatherSettings>('/weather-settings', json('PUT', policyDraft.value))
    policyDraft.value.revision = policy.value.revision
    ElMessage.success('天气预警设置已保存，后台采集进程将读取新配置'); emit('saved')
  } catch (error) { if (error instanceof Error) ElMessage.error(error.message) }
  finally { saving.value = false }
}
async function saveCredentials() {
  if (!credentials.value) return
  saving.value = true
  try {
    const values = Object.fromEntries(Object.entries(credentialsDraft.value).map(([key, value]) => [key, value.trim()])) as typeof credentialsDraft.value
    if (!values.apiHost || !values.projectId || (authType.value === 'jwt' && (!values.credentialId || !values.developerId))) throw new Error('请填写对应认证方式的完整账号资料')
    if (authType.value === 'jwt' && !credentials.value.hasPrivateKey && !privateKey.value) throw new Error('请上传Ed25519私钥文件')
    if (authType.value === 'api_key' && !credentials.value.hasApiKey && !apiKey.value.trim()) throw new Error('请输入API Key')
    const payload: WeatherCredentialsInput = { revision: credentials.value.revision, ...values, authType: authType.value, ...(authType.value === 'api_key' ? apiKey.value.trim() ? { apiKey: apiKey.value.trim() } : {} : privateKey.value ? { privateKey: privateKey.value } : {}) }
    credentials.value = await api<WeatherCredentials>('/weather-credentials', json('PUT', payload))
    credentialsDraft.value = { apiHost: credentials.value.apiHost, credentialId: credentials.value.credentialId, developerId: credentials.value.developerId, projectId: credentials.value.projectId }
    ElMessage.success('天气账号已保存到后端；实际可用性请查看启用后的采集结果'); emit('saved')
  } catch (error) { if (error instanceof Error) ElMessage.error(error.message) }
  finally { clearPrivateKey(); saving.value = false }
}
</script>
<template>
  <div v-if="canConfigure || canManageCredentials" class="actions weather-settings-trigger"><el-button @click="open">天气预警设置</el-button></div>
  <el-dialog v-model="dialog" class="weather-settings-dialog" title="天气预警设置" width="720px" destroy-on-close :close-on-click-modal="false" :close-on-press-escape="!loading && !saving && !readingKey" :show-close="!loading && !saving && !readingKey" @close="clearPrivateKey">
    <p v-if="loading" aria-live="polite">正在读取本单位天气配置…</p>
    <el-form v-if="canConfigure && policy" label-position="top" @submit.prevent="savePolicy">
      <h3>采集与预警规则</h3>
      <el-form-item label="天气采集"><DisabledHint :reason="(saving) ? (loading ? '正在读取天气配置，请稍候' : readingKey ? '正在读取私钥文件，请等待完成' : '正在保存天气配置，请等待完成') : ''"><el-switch v-model="policyDraft.enabled" aria-label="启用天气采集" :disabled="saving" active-text="启用" inactive-text="暂停" /></DisabledHint></el-form-item>
      <el-form-item label="采集间隔（秒，60至3600）"><DisabledHint :reason="(saving) ? (loading ? '正在读取天气配置，请稍候' : readingKey ? '正在读取私钥文件，请等待完成' : '正在保存天气配置，请等待完成') : ''"><input v-model.number="policyDraft.pollSeconds" aria-label="采集间隔" type="number" min="60" max="3600" step="1" :disabled="saving" required></DisabledHint></el-form-item>
      <el-form-item label="数据陈旧时限（秒，至少为采集间隔的两倍）"><DisabledHint :reason="(saving) ? (loading ? '正在读取天气配置，请稍候' : readingKey ? '正在读取私钥文件，请等待完成' : '正在保存天气配置，请等待完成') : ''"><input v-model.number="policyDraft.freshSeconds" aria-label="数据陈旧时限" type="number" :min="policyDraft.pollSeconds * 2" max="10800" step="1" :disabled="saving" required></DisabledHint></el-form-item>
      <el-form-item label="关注的正式预警类别"><DisabledHint :reason="(saving) ? (loading ? '正在读取天气配置，请稍候' : readingKey ? '正在读取私钥文件，请等待完成' : '正在保存天气配置，请等待完成') : ''" block><el-select v-model="policyDraft.eventCodes" aria-label="关注预警类别" multiple filterable allow-create default-first-option :disabled="saving" placeholder="选择类别，或输入供应方官方四位事件代码"><el-option v-for="item in categories" :key="item.code" :value="item.code" :label="item.label + '（' + item.code + '）'" /></el-select></DisabledHint></el-form-item>
      <p class="muted">关注类别决定哪些正式预警进入管理员处理流程，并通知指定管理员。配置不会根据温度或湿度自动宣布火灾。</p>
      <p v-if="policy.updatedAt" class="muted">{{ policy.updatedBy }} · {{ dateText(policy.updatedAt) }}</p>
      <DisabledHint :reason="(saving) ? '正在处理，请等待当前操作完成' : (loading || readingKey) ? (loading ? '正在读取天气配置，请稍候' : readingKey ? '正在读取私钥文件，请等待完成' : '正在保存天气配置，请等待完成') : ''"><el-button type="primary" native-type="submit" :loading="saving" :disabled="loading || readingKey">保存采集与预警设置</el-button></DisabledHint>
    </el-form>
    <el-form v-if="canManageCredentials && credentials" label-position="top" @submit.prevent="saveCredentials">
      <h3>天气服务账号</h3>
      <el-form-item label="认证方式"><el-select v-model="authType" aria-label="天气认证方式" :disabled="saving" @change="clearPrivateKey"><el-option label="JWT（推荐）" value="jwt" /><el-option label="API Key" value="api_key" /></el-select></el-form-item>
      <el-form-item v-if="authType === 'api_key'" label="API Key（只写，不回显；留空保留原密钥）"><input v-model="apiKey" aria-label="天气API Key" type="password" autocomplete="new-password" maxlength="128" :disabled="saving"></el-form-item>
      <el-alert title="账号参数和密钥保存到后端。保存仅校验配置，不代表天气服务已连通。" type="info" :closable="false" />
      <el-form-item label="API Host（控制台分配的纯主机名）"><DisabledHint :reason="(saving) ? (loading ? '正在读取天气配置，请稍候' : readingKey ? '正在读取私钥文件，请等待完成' : '正在保存天气配置，请等待完成') : ''"><input v-model="credentialsDraft.apiHost" aria-label="天气API Host" autocomplete="off" maxlength="253" :disabled="saving" required></DisabledHint></el-form-item>
      <el-form-item v-if="authType === 'jwt'" label="凭据ID"><DisabledHint :reason="(saving) ? (loading ? '正在读取天气配置，请稍候' : readingKey ? '正在读取私钥文件，请等待完成' : '正在保存天气配置，请等待完成') : ''"><input v-model="credentialsDraft.credentialId" aria-label="天气凭据ID" autocomplete="off" maxlength="128" :disabled="saving" required></DisabledHint></el-form-item>
      <el-form-item v-if="authType === 'jwt'" label="开发者ID"><DisabledHint :reason="(saving) ? (loading ? '正在读取天气配置，请稍候' : readingKey ? '正在读取私钥文件，请等待完成' : '正在保存天气配置，请等待完成') : ''"><input v-model="credentialsDraft.developerId" aria-label="天气开发者ID" autocomplete="off" maxlength="128" :disabled="saving" required></DisabledHint></el-form-item>
      <el-form-item label="项目ID"><DisabledHint :reason="(saving) ? (loading ? '正在读取天气配置，请稍候' : readingKey ? '正在读取私钥文件，请等待完成' : '正在保存天气配置，请等待完成') : ''"><input v-model="credentialsDraft.projectId" aria-label="天气项目ID" autocomplete="off" maxlength="128" :disabled="saving" required></DisabledHint></el-form-item>
      <el-form-item v-if="authType === 'jwt'" label="Ed25519私钥文件（PEM，最多4KB）"><DisabledHint :reason="(saving || readingKey) ? (loading ? '正在读取天气配置，请稍候' : readingKey ? '正在读取私钥文件，请等待完成' : '正在保存天气配置，请等待完成') : ''"><input ref="fileInput" aria-label="天气私钥文件" type="file" accept=".pem,.key" :disabled="saving || readingKey" @change="readKey"></DisabledHint></el-form-item>
      <p v-if="readingKey" aria-live="polite">正在读取所选私钥文件…</p>
      <p v-if="authType === 'jwt'">{{ credentials.hasPrivateKey ? '后端已保存私钥；不重新上传则保留原密钥。' : '尚未配置私钥，请上传。' }}<span v-if="keyFileName"> 已选择：{{ keyFileName }}</span></p>
      <p v-if="credentials.keyUpdatedAt" class="muted">私钥更新时间：{{ dateText(credentials.keyUpdatedAt) }}</p>
      <p v-if="credentials.updatedAt" class="muted">{{ credentials.updatedBy }} · {{ dateText(credentials.updatedAt) }}</p>
      <DisabledHint :reason="(saving) ? '正在处理，请等待当前操作完成' : (loading || readingKey) ? (loading ? '正在读取天气配置，请稍候' : readingKey ? '正在读取私钥文件，请等待完成' : '正在保存天气配置，请等待完成') : ''"><el-button native-type="submit" :loading="saving" :disabled="loading || readingKey">保存天气账号</el-button></DisabledHint>
    </el-form>
    <p v-else-if="canConfigure && !canManageCredentials" class="muted">天气账号资料由具有维护权限的人员配置。</p>
    <template #footer><DisabledHint :reason="(loading || saving || readingKey) ? (loading ? '正在读取天气配置，请稍候' : readingKey ? '正在读取私钥文件，请等待完成' : '正在保存天气配置，请等待完成') : ''"><el-button :disabled="loading || saving || readingKey" @click="dialog = false">关闭设置</el-button></DisabledHint></template>
  </el-dialog>
</template>

<style scoped>.weather-settings-trigger{margin:0}</style>
