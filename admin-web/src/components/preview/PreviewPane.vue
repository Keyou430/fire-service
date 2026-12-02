<script setup lang="ts">
import { computed, nextTick, ref, watch } from 'vue'
import { ElAlert, ElEmpty, ElSegmented, ElSelect, ElOption, ElSkeleton, ElSwitch } from 'element-plus'
import PhoneFrame from './PhoneFrame.vue'
import MpArticleDetail from './MpArticleDetail.vue'
import MpNewsRow from './MpNewsRow.vue'
import MpDailyCard from './MpDailyCard.vue'
import MpNoticeCard from './MpNoticeCard.vue'
import StatusTag from '../common/StatusTag.vue'
import { sanitizePreview } from '../../preview/sanitize'
import { decorateCaseFragment } from '../../preview/caseDecorate'
const props = defineProps<{ title: string; summary: string; html: string; kind: 'news' | 'notice'; publishedAt?: string | null; verifyState: 'local' | 'verifying' | 'verified' | 'stale' | 'error'; revision?: number; error?: string; cursorSection?: number; grayPublication?: boolean }>()
const view = ref('detail'), phoneWidth = ref(414), follow = ref(true), phone = ref<InstanceType<typeof PhoneFrame>>()
const views = [{ label: '详情页', value: 'detail' }, { label: '列表行', value: 'row' }, { label: '每日卡', value: 'daily' }]
watch(() => props.kind, () => { view.value = 'detail' })
const html = computed(() => { const container = document.createElement('div'); container.append(decorateCaseFragment(sanitizePreview(props.html, props.grayPublication))); return container.innerHTML })
const empty = computed(() => !props.title.trim() && !html.value.replace(/<[^>]*>/g, '').trim() && !html.value.includes('<img') && !html.value.includes('<video'))
const date = computed(() => { const time = Date.parse(props.publishedAt || ''); return Number.isFinite(time) ? new Date(time + 8 * 3600_000).toISOString().slice(0, 10) : '' })
const dailyLabel = computed(() => !date.value ? '每日消防资讯' : date.value === new Date(Date.now() + 8 * 3600_000).toISOString().slice(0, 10) ? '今日消防资讯' : '最新消防资讯')
const verification = computed(() => ({ local: ['draft', '本地实时预览'], verifying: ['pending', '正在保存并核验…'], verified: ['published', '服务端已核验 · 修订 r' + props.revision], stale: ['stale', '已修改，未核验'], error: ['failed', '核验失败'] }[props.verifyState]))
watch(() => props.cursorSection, async index => { if (follow.value && props.kind === 'news' && view.value === 'detail' && index != null && index >= 0) { await nextTick(); phone.value?.scrollHeading(index) } })
function preventNavigation(event: MouseEvent) { if ((event.target as Element).closest('a')) event.preventDefault() }
</script>
<template>
  <section class="preview-pane" aria-label="员工端实时预览">
    <header class="preview-toolbar">
      <el-segmented v-if="kind === 'news'" v-model="view" :options="views" size="small" aria-label="员工端预览视图" />
      <span v-else class="muted">固定宣导预览</span>
      <div class="preview-pane-actions"><slot name="actions" /></div>
    </header>
    <div class="preview-verification">
      <StatusTag :status="verification[0]!" :label="verification[1]" />
      <div class="preview-options"><el-switch v-if="kind === 'news' && view === 'detail'" v-model="follow" active-text="跟随段落" size="small" /><el-select v-model="phoneWidth" size="small" aria-label="手机逻辑宽度" class="phone-width"><el-option v-for="size in [320,375,414]" :key="size" :label="size + 'px'" :value="size" /></el-select></div>
    </div>
    <el-alert v-if="verifyState === 'error'" :title="error || '核验失败，本地预览已保留；可重试保存并预览'" type="error" :closable="false" />
    <div class="preview-canvas" @click="preventNavigation"><el-skeleton v-if="verifyState === 'verifying'" :rows="8" animated /><el-empty v-else-if="empty" description="开始输入后在此预览" /><PhoneFrame v-else ref="phone" :width="phoneWidth" :title="kind === 'notice' || view === 'daily' ? '消防安全专区' : view === 'row' ? '消防资讯' : '资讯详情'"><MpNoticeCard v-if="kind === 'notice'" :title="title" :html="html" /><MpNewsRow v-else-if="view === 'row'" :title="title" :summary="summary" :date="date" /><MpDailyCard v-else-if="view === 'daily'" :title="title" :summary="summary" :date="date" :label="dailyLabel" /><MpArticleDetail v-else :title="title" :html="html" :date="date" /></PhoneFrame></div>
    <p class="preview-note muted">小程序样式预览 · 链接不跳转，以微信实际显示为准。</p>
  </section>
</template>
<style scoped>
.preview-pane{display:flex;flex-direction:column;height:100%;min-width:0;overflow:hidden;border:1px solid var(--fs-border);border-radius:8px;background:var(--fs-surface)}
.preview-toolbar{display:flex;justify-content:space-between;align-items:center;gap:4px;flex:none;min-height:48px;padding:8px 12px;border-bottom:1px solid var(--fs-border)}
.preview-toolbar>.el-segmented{font-size:12px;min-width:0;--el-segmented-item-small-padding:0 7px}
.preview-pane-actions{display:flex;align-items:center;flex:none;margin-left:auto;gap:2px}
.preview-pane-actions :deep(.el-button){padding:4px 6px;height:28px;font-size:12px}
.preview-pane-actions :deep(.el-button+.el-button){margin-left:0}
.preview-verification{display:flex;justify-content:space-between;align-items:center;gap:8px;flex:none;min-height:48px;padding:6px 12px;border-bottom:1px solid var(--fs-border)}
.preview-options{display:flex;align-items:center;gap:8px;flex:none}
.phone-width{width:78px}
.preview-options :deep(.el-switch__label){font-size:12px}
.preview-canvas{flex:1;min-height:0;overflow:hidden;background:var(--fs-preview-canvas)}
.preview-canvas>.el-skeleton{padding:24px}
.preview-canvas>.el-empty{height:100%;padding:12px}
.preview-note{flex:none;padding:8px 12px;margin:0;border-top:1px solid var(--fs-border)}
@media(max-width:700px){.preview-toolbar{flex-wrap:wrap;padding:6px 8px}.preview-verification{padding:6px 8px}.preview-options{gap:6px}.preview-toolbar>.el-segmented{--el-segmented-item-small-padding:0 5px}}
</style>
