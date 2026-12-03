<script setup lang="ts">
import DisabledHint from './common/DisabledHint.vue'
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { ElAlert, ElButton } from 'element-plus'
import { api, type YiyiCapabilities } from '../api'
const props = defineProps<{ permissions: string[] }>()
const capability = ref<YiyiCapabilities | null>(null), loading = ref(false), error = ref('')
const canInspect = computed(() => props.permissions.some(value => ['fire.content.edit', 'fire.content.publish', 'fire.content.send'].includes(value)))
const canSend = computed(() => props.permissions.includes('fire.content.send'))
const protocolMatches = computed(() => capability.value?.recipientPolicy === 'configured' && capability.value.immediateOnly === true)
const available = computed(() => capability.value?.available === true && protocolMatches.value && canSend.value)
const reason = computed(() => !canSend.value ? '当前账号没有邑邑发送权限；不能发起发送。' : !capability.value?.available ? capability.value?.reason || '邑邑发送接口尚未接入，不能发送' : !protocolMatches.value ? '当前接收人策略与固定接收人、仅立即发送协议不一致，不能发送' : '邑邑通知可用，发送前仍须核对并人工确认立即发送')
let generation = 0
async function load() {
  if (!canInspect.value || loading.value) return
  const current = ++generation
  loading.value = true; error.value = ''; capability.value = null
  try {
    const value = await api<YiyiCapabilities>('/manual-yiyi/capabilities')
    if (current === generation && canInspect.value) capability.value = value
  } catch (failure) { if (current === generation) error.value = (failure as Error).message }
  finally { if (current === generation) loading.value = false }
}
watch(() => props.permissions.join(','), () => { generation++; capability.value = null; error.value = ''; loading.value = false; void load() })
onMounted(load)
onBeforeUnmount(() => { generation++ })
</script>
<template>
  <section aria-label="邑邑通知接入状态" class="manual-yiyi-status">
    <h3>邑邑通知</h3>
    <p class="muted">与“数管管理员通知”独立；可用仅表示允许进入核对流程，不代表消息已送达或已读。</p>
    <p class="muted">接收人由上游后端固定配置，仅支持人工确认立即发送，不支持选择接收人或预约发送。</p>
    <p class="muted">发送分为两部分：一条标题及全部正文文本 ＋ 一个附件（图片或视频二选一）；视频以链接卡片发送，不另发文章卡片。无附件时仅发送文本；文本上限为 1000 个 Unicode 码点，不自动拆分。</p>
    <p v-if="!canInspect">当前身份无权查看邑邑通知能力。</p>
    <p v-else-if="loading" role="status">正在核验邑邑通知能力…</p>
    <el-alert v-else-if="error" title="邑邑通知状态核验失败，不能判定已接入" :description="error" type="error" :closable="false" />
    <el-alert v-else-if="capability" :title="reason" :type="available ? 'success' : 'warning'" :closable="false" />
    <DisabledHint v-if="canInspect" :reason="loading ? '正在核对邑邑接入状态，请稍候' : ''"><el-button :disabled="loading" :loading="loading" @click="load">重新核验邑邑通知</el-button></DisabledHint>
  </section>
</template>
<style scoped>.manual-yiyi-status{margin-top:24px;display:grid;gap:12px}.manual-yiyi-status h3,.manual-yiyi-status p{margin:0}.manual-yiyi-status>.el-button{justify-self:start}</style>
