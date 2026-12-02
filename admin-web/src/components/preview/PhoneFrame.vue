<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
const props = withDefaults(defineProps<{ width?: number; title?: string }>(), { width: 375, title: '资讯详情' })
const host = ref<HTMLElement>(), body = ref<HTMLElement>(), available = ref(423), availableHeight = ref(712)
let observer: ResizeObserver | undefined
const scale = computed(() => Math.max(.2, Math.min(1, (available.value - 32) / props.width)))
const frameHeight = computed(() => Math.max(160, Math.floor((availableHeight.value - 32) / scale.value)))
function scrollHeading(index: number) { const container = body.value, heading = container?.querySelectorAll('h2')[index]; if (container && heading) container.scrollTo({ top: heading.getBoundingClientRect().top - container.getBoundingClientRect().top + container.scrollTop - 12, behavior: matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth' }) }
defineExpose({ scrollHeading })
onMounted(() => { if (host.value) { available.value = host.value.clientWidth; availableHeight.value = host.value.clientHeight; observer = new ResizeObserver(entries => { available.value = entries[0]?.contentRect.width || 423; availableHeight.value = host.value?.clientHeight || 712 }); observer.observe(host.value) } })
onBeforeUnmount(() => observer?.disconnect())
</script>
<template><div ref="host" class="phone-fit"><p v-if="scale < 1" class="muted">缩放 {{ Math.round(scale * 100) }}% · 逻辑宽度 {{ width }}px</p><div class="phone-scale-space" :style="{ width: width * scale + 'px', height: frameHeight * scale + 'px' }"><div class="phone-frame mp-screen" :style="{ width: width + 'px', height: frameHeight + 'px', '--rpx': width / 750 + 'px', transform: 'scale(' + scale + ')' }"><header class="phone-nav">{{ title }}</header><div ref="body" class="phone-body mp-page-root"><slot /></div></div></div></div></template>
<style scoped>.phone-fit{position:relative;width:100%;height:100%;padding:16px 0;min-width:0;overflow:hidden}.phone-fit>p{position:absolute;top:2px;left:8px;z-index:1;margin:0;padding:0 4px;background:var(--fs-surface);font-size:10px;line-height:14px;border-radius:3px}.phone-scale-space{margin:0 auto;position:relative}.phone-frame{display:flex;flex-direction:column;transform-origin:top left;border:1px solid var(--fs-border-strong);border-radius:28px;background:#f5f7fb;overflow:hidden;box-shadow:var(--fs-shadow-1)}.phone-nav{height:44px;flex:none;display:grid;place-items:center;font-size:16px;font-weight:600;color:#000;background:#f5f7fb}.phone-body{flex:1;min-height:0;overflow:auto;overscroll-behavior:contain;text-align:left}</style>
