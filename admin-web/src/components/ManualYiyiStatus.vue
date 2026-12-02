<script setup lang="ts">
import DisabledHint from './common/DisabledHint.vue'
import { computed, onMounted, ref } from 'vue'
import { ElAlert, ElButton } from 'element-plus'
import { api, type YiyiCapabilities } from '../api'
const props = defineProps<{ permissions: string[] }>()
const capability = ref<YiyiCapabilities | null>(null), loading = ref(false), error = ref('')
const canInspect = computed(() => props.permissions.some(value => ['fire.content.edit', 'fire.content.publish', 'fire.content.send'].includes(value)))
const canSend = computed(() => props.permissions.includes('fire.content.send'))
async function load() {
  if (!canInspect.value || loading.value) return
  loading.value = true; error.value = ''; capability.value = null
  try { capability.value = await api<YiyiCapabilities>('/manual-yiyi/capabilities') }
  catch (failure) { error.value = (failure as Error).message }
  finally { loading.value = false }
}
onMounted(load)
</script>
<template>
  <section aria-label="邑邑成员通知接入状态" class="manual-yiyi-status">
    <h3>邑邑成员通知</h3>
    <p class="muted">与“数管管理员通知”独立；可用仅表示允许进入核对流程，不代表消息已送达。</p>
    <p v-if="!canInspect">当前身份无权查看成员通知能力。</p>
    <p v-else-if="loading" role="status">正在核验成员通知能力…</p>
    <el-alert v-else-if="error" title="成员通知状态核验失败，不能判定已接入" :description="error" type="error" :closable="false" />
    <template v-else-if="capability">
      <p v-if="!canSend">当前账号没有邑邑发送权限；不能选择成员或发起发送。</p>
      <el-alert :title="capability.available && canSend ? '成员通知可用，发送前仍须核对并确认' : capability.reason || '当前身份不可发送'" :type="capability.available && canSend ? 'success' : 'warning'" :closable="false" />
    </template>
    <DisabledHint v-if="canInspect" :reason="(loading) ? '正在处理，请等待当前操作完成' : (false) ? ('正在核对邑邑接入状态，请稍候') : ''"><el-button :loading="loading" @click="load">重新核验成员通知</el-button></DisabledHint>
  </section>
</template>
<style scoped>.manual-yiyi-status{margin-top:24px;display:grid;gap:12px}.manual-yiyi-status h3,.manual-yiyi-status p{margin:0}.manual-yiyi-status>.el-button{justify-self:start}</style>
