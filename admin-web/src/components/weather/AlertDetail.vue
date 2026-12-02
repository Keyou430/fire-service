<script setup lang="ts">
import DisabledHint from '../common/DisabledHint.vue'
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { ElButton, ElEmpty, ElProgress } from 'element-plus'
import type { AlertPage } from '../../api'
import { dateText } from '../../schedule'
import StatusTag from '../common/StatusTag.vue'
const props = defineProps<{ alert: AlertPage['items'][number] | null; busy: boolean; canGenerate?: boolean }>()
const emit = defineEmits<{ decide: [action: 'ignore' | 'defer']; generate: [] }>()
const now = ref(Date.now()); let timer: ReturnType<typeof setInterval> | undefined
onMounted(() => { timer = setInterval(() => { now.value = Date.now() }, 60_000) })
onBeforeUnmount(() => clearInterval(timer))
const progress = computed(() => { const from = Date.parse(props.alert?.validFrom || ''), to = Date.parse(props.alert?.expiresAt || ''); return Number.isFinite(from) && Number.isFinite(to) && to > from ? Math.max(0, Math.min(100, (now.value - from) / (to - from) * 100)) : null })
</script>
<template><section class="alert-detail" aria-label="预警详情"><el-empty v-if="!alert" description="选择左侧预警查看详情" /><template v-else><header><StatusTag :status="alert.status" /><h2>{{ alert.title }}</h2><p class="muted">{{ alert.source }} · {{ alert.region }}</p></header><p class="muted">生效 {{ dateText(alert.validFrom) }}<br>失效 {{ dateText(alert.expiresAt) }}</p><el-progress v-if="progress !== null" :percentage="Math.round(progress)" :show-text="false" :color="'var(--fs-warning)'" aria-label="预警有效期已过进度" /><p v-else class="muted">有效期未知，请核对来源信息</p><p class="alert-description">{{ alert.description }}</p><p v-for="text in alert.attributions || []" :key="text" class="muted">{{ text }}</p><div class="actions"><DisabledHint :reason="!canGenerate ? '需要天气查看与内容编辑权限' : alert.status !== 'active' ? '仅有效预警可以生成草稿' : busy ? '正在处理，请稍候' : ''"><el-button type="primary" :disabled="busy || !canGenerate || alert.status !== 'active'" @click="emit('generate')">生成资讯草稿</el-button></DisabledHint><DisabledHint :reason="(busy) ? ('正在处理当前操作，请稍候再试') : ''"><el-button :disabled="busy" @click="emit('decide','ignore')">忽略</el-button></DisabledHint><DisabledHint :reason="(busy) ? ('正在处理当前操作，请稍候再试') : ''"><el-button :disabled="busy" @click="emit('decide','defer')">暂缓处理</el-button></DisabledHint></div></template></section></template>
<style scoped>.alert-detail{height:100%;overflow:auto;padding:20px;background:var(--fs-surface);border:1px solid var(--fs-border);border-radius:8px}.alert-detail h2{font-size:16px;line-height:24px;margin:12px 0}.alert-description{font-size:15px;line-height:27px;white-space:pre-wrap;overflow-wrap:anywhere}.alert-detail .actions{border-top:1px solid var(--fs-border);padding-top:16px}</style>
