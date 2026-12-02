<script setup lang="ts">
import { ElTooltip } from 'element-plus'
defineProps<{ reason?: string; help?: string; block?: boolean; menu?: boolean }>()
</script>
<template>
  <el-tooltip :content="reason || help || ''" :disabled="!reason && !help" :trigger="['hover', 'focus']" :show-after="0" :hide-after="0" placement="bottom" :enterable="false">
    <span class="disabled-hint" :class="{ 'is-block': block, 'is-menu': menu, 'has-reason': !!reason }" :tabindex="reason ? 0 : undefined" :aria-description="reason || undefined" :data-disabled-reason="reason || undefined"><slot /></span>
  </el-tooltip>
</template>
<style scoped>
.disabled-hint{display:inline-flex;align-items:center;vertical-align:middle;min-width:0;max-width:100%}
.disabled-hint.is-block{display:flex;width:100%}
.disabled-hint.is-block > :deep(*){flex:1;min-width:0}
.disabled-hint:has(> input:not([type=checkbox]):not([type=radio]):not([type=file])){flex:1}
.disabled-hint.is-menu{display:flex;flex:1;padding:5px 16px}
:global(.el-dropdown-menu__item:has(> .disabled-hint.is-menu)){padding:0}
.disabled-hint.has-reason{cursor:not-allowed}
.disabled-hint.has-reason :deep(:disabled),.disabled-hint.has-reason :deep([aria-disabled=true]),.disabled-hint.has-reason :deep(.is-loading){pointer-events:none}
.disabled-hint:focus-visible{outline:2px solid var(--fs-primary);outline-offset:2px;border-radius:4px}
</style>
