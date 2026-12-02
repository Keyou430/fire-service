<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { ElButton, ElSegmented, ElSlider, ElSplitter, ElSplitterPanel } from 'element-plus'
const props = withDefaults(defineProps<{ storageKey: string; compact?: boolean; defaultRatio?: number; defaultStart?: number; minStart?: number; minEnd?: number; collapsible?: boolean; fullscreen?: boolean; mode?: 'split' | 'start-only' | 'end-only'; breakpoint?: number; single?: boolean; stackOnNarrow?: boolean; startOnlyOnNarrow?: boolean; startLabel?: string; endLabel?: string }>(), { defaultRatio: .58, minStart: 440, minEnd: 360, collapsible: false, fullscreen: true, mode: 'split', breakpoint: 960, single: false, stackOnNarrow: false, startOnlyOnNarrow: false, startLabel: '编辑', endLabel: '预览' })
const emit = defineEmits<{ 'update:mode': [mode: 'split' | 'start-only' | 'end-only']; width: [width: number] }>()
const container = ref<HTMLElement>(), toolbar = ref<HTMLElement>(), startContent = ref<HTMLElement>(), endContent = ref<HTMLElement>()
const width = ref(0), ratio = ref(props.defaultRatio), startSize = ref<number | string>('58%'), endSize = ref<number | string>('42%'), tab = ref('start')
let observer: ResizeObserver | undefined
const narrow = computed(() => props.single || width.value > 0 && width.value < Math.max(props.breakpoint, props.minStart + props.minEnd + 12))
const stacked = computed(() => narrow.value && props.stackOnNarrow)
const activeMode = computed(() => props.compact ? props.mode : stacked.value ? 'split' : narrow.value ? props.startOnlyOnNarrow || tab.value === 'start' ? 'start-only' : 'end-only' : props.mode)
const minPercent = computed(() => width.value ? Math.ceil(props.minStart / width.value * 100) : 20)
const maxPercent = computed(() => width.value ? Math.floor((width.value - props.minEnd) / width.value * 100) : 80)
const percent = computed({ get: () => Math.round(ratio.value * 100), set: value => { ratio.value = value / 100; applySizes() } })
function applySizes() {
  if (activeMode.value !== 'split') { startSize.value = activeMode.value === 'start-only' ? '100%' : 0; endSize.value = activeMode.value === 'end-only' ? '100%' : 0; return }
  if (stacked.value) { startSize.value = '50%'; endSize.value = '50%'; return }
  if (!width.value) return
  const size = Math.min(width.value - props.minEnd, Math.max(props.minStart, width.value * ratio.value))
  startSize.value = size; endSize.value = Math.max(0, width.value - size)
}
function remember() {
  if (activeMode.value !== 'split' || narrow.value || !width.value) return
  ratio.value = Number(startSize.value) / width.value
  try { localStorage.setItem(props.storageKey, String(ratio.value)) } catch { /* Storage is optional. */ }
}
function restore() { ratio.value = props.defaultStart && width.value ? props.defaultStart / width.value : props.defaultRatio; applySizes(); remember() }
// The library inserts a drag mask on mousedown, so native dblclick may never fire.
function dividerMouseDown(event: MouseEvent) {
  if (event.detail === 2 && (event.target as Element).closest('.el-splitter-bar__dragger')) { event.preventDefault(); event.stopPropagation(); restore() }
}
function resetDivider(event: MouseEvent) { if ((event.target as Element).closest('.el-splitter-bar__dragger')) restore() }
function dividerKey(event: KeyboardEvent) {
  if (!(event.target as Element).closest('.el-splitter-bar__dragger') || activeMode.value !== 'split') return
  if (['ArrowLeft','ArrowRight','Home','End','Enter'].includes(event.key)) {
    event.preventDefault()
    if (event.key === 'Enter') restore()
    else { percent.value = Math.max(minPercent.value, Math.min(maxPercent.value, event.key === 'Home' ? minPercent.value : event.key === 'End' ? maxPercent.value : percent.value + (event.key === 'ArrowRight' ? 2 : -2))); remember() }
  }
}
function syncDivider() {
  const handle = container.value?.querySelector<HTMLElement>('.el-splitter-bar__dragger')
  if (!handle) return
  handle.tabIndex = activeMode.value === 'split' && !narrow.value ? 0 : -1
  for (const [key,value] of Object.entries({ role: 'separator', 'aria-orientation': 'vertical', 'aria-label': props.startLabel + '与' + props.endLabel + '分隔条', 'aria-valuemin': minPercent.value, 'aria-valuemax': maxPercent.value, 'aria-valuenow': percent.value, title: '拖动调整宽度；双击或按 Enter 重置；方向键微调' })) handle.setAttribute(key, String(value))
}
watch([width, activeMode, percent], syncDivider, { flush: 'post' })
function setMode(mode: 'split' | 'start-only' | 'end-only') { emit('update:mode', mode) }
function escape(event: KeyboardEvent) { if (!event.defaultPrevented && props.mode === 'end-only') { event.preventDefault(); setMode('split'); toolbar.value?.focus() } }
watch([width, activeMode], () => {
  const hidden = activeMode.value === 'end-only' ? startContent.value : activeMode.value === 'start-only' ? endContent.value : undefined
  if (hidden?.contains(document.activeElement)) toolbar.value?.focus()
  applySizes()
}, { flush: 'pre' })
onMounted(async () => {
  try { const value = Number(localStorage.getItem(props.storageKey)); if (Number.isFinite(value) && value > 0 && value < 1) ratio.value = value } catch { /* Use the default layout. */ }
  if (container.value) { width.value = container.value.clientWidth; try { if (!localStorage.getItem(props.storageKey) && props.defaultStart && width.value) ratio.value = props.defaultStart / width.value } catch { if (props.defaultStart && width.value) ratio.value = props.defaultStart / width.value } emit('width', width.value); applySizes(); observer = new ResizeObserver(entries => { width.value = entries[0]?.contentRect.width || 0; emit('width', width.value) }); observer.observe(container.value) }
})
onBeforeUnmount(() => observer?.disconnect())
</script>
<template>
  <div ref="container" class="workspace-split" :class="{ 'is-compact': compact, 'is-single': activeMode !== 'split', 'is-stacked': stacked }" @keydown.esc="escape" @keydown="dividerKey" @mousedown.capture="dividerMouseDown">
    <div v-if="!compact" ref="toolbar" class="split-toolbar" tabindex="-1" aria-label="工作区布局">
      <el-segmented v-if="narrow && !stacked && !startOnlyOnNarrow" v-model="tab" :options="[{ label: startLabel, value: 'start' }, { label: endLabel, value: 'end' }]" :aria-label="startLabel + '与' + endLabel + '切换'" />
      <template v-if="!narrow && activeMode === 'split'"><label class="split-size-label">{{ startLabel }}宽度<el-slider v-model="percent" :min="minPercent" :max="Math.max(minPercent, maxPercent)" :aria-label="startLabel + '区域宽度百分比'" @change="remember" /></label><el-button text @click="restore">恢复默认布局</el-button></template>
      <span v-if="narrow && startOnlyOnNarrow" class="muted">{{ startLabel }}</span><div class="split-mode-actions"><el-button v-if="!narrow && collapsible && mode !== 'end-only'" text @click="setMode(mode === 'start-only' ? 'split' : 'start-only')">{{ mode === 'start-only' ? '展开' : '收起' }}{{ endLabel }}</el-button><el-button v-if="!narrow && fullscreen" text @click="setMode(mode === 'end-only' ? 'split' : 'end-only')">{{ mode === 'end-only' ? '退出全屏' : endLabel + '全屏' }}</el-button></div>
    </div>
    <el-splitter class="split-panels" @resize-end="remember" @dblclick="resetDivider">
      <el-splitter-panel v-model:size="startSize" class="split-start" :min="activeMode === 'split' && !narrow ? minStart : undefined" :resizable="activeMode === 'split' && !narrow">
        <section v-show="activeMode !== 'end-only'" ref="startContent" class="split-content" :aria-label="startLabel" :aria-hidden="activeMode === 'end-only' ? true : undefined" :inert="activeMode === 'end-only' || undefined"><slot name="start" /></section>
      </el-splitter-panel>
      <el-splitter-panel v-model:size="endSize" class="split-end" :min="activeMode === 'split' && !narrow ? minEnd : undefined" :resizable="activeMode === 'split' && !narrow">
        <section v-show="activeMode !== 'start-only'" ref="endContent" class="split-content" :aria-label="endLabel" :aria-hidden="activeMode === 'start-only' ? true : undefined" :inert="activeMode === 'start-only' || undefined"><slot name="end" /></section>
      </el-splitter-panel>
    </el-splitter>
  </div>
</template>
<style scoped>
.workspace-split{display:flex;flex-direction:column;height:100%;min-height:0;min-width:0}.split-toolbar{min-height:44px;display:flex;align-items:center;gap:12px;flex-wrap:wrap;padding:4px 0 8px}.split-size-label{display:flex;align-items:center;gap:12px;font-size:12px;color:var(--fs-text-3)}.split-size-label .el-slider{width:100px}.split-mode-actions{margin-left:auto;display:flex;flex-wrap:wrap}.split-mode-actions .el-button+.el-button{margin-left:0}.split-panels{flex:1;min-height:0;--el-splitter-bar-size:8px;--el-splitter-bar-dragging-color:var(--fs-primary)}.split-content{height:100%;min-width:0;min-height:0;overflow:hidden}.is-single :deep(.el-splitter-bar),.is-stacked :deep(.el-splitter-bar){display:none}.is-stacked .split-panels{display:flex;flex-direction:column-reverse;overflow:auto}.is-stacked :deep(.el-splitter-panel){flex:none!important;flex-basis:auto!important;overflow:visible}.is-stacked .split-content{height:auto;overflow:visible}.is-stacked .split-end{min-height:360px}.is-stacked .split-start{margin-top:16px}.is-compact :deep(.el-splitter-bar__dragger:focus-visible){outline:2px solid var(--fs-primary);outline-offset:1px}@media(max-width:700px){.workspace-split{height:760px;min-height:600px}.is-stacked{height:auto}.split-toolbar{position:sticky;top:0;z-index:3;background:var(--fs-bg)}}
</style>
