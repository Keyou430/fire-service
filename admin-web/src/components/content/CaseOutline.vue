<script setup lang="ts">
import DisabledHint from '../common/DisabledHint.vue'
import { computed } from 'vue'
import { ElButton, ElTag } from 'element-plus'
import { caseOutline } from '../../caseOutline'
const props = defineProps<{ html: string; disabled?: boolean; disabledReason?: string }>()
const emit = defineEmits<{ focus: [index: number]; insert: [] }>()
const sections = computed(() => caseOutline(props.html))
const used = computed(() => sections.value.some(section => section.index !== null))
</script>
<template><div class="case-outline" aria-label="案例结构提示"><template v-if="used"><span class="muted">案例结构</span><DisabledHint v-for="section in sections" :key="section.label" :reason="(section.index === null) ? ('正文缺少“' + section.label + '”标题，请先插入对应结构后再定位') : ''"><el-button text size="small" :disabled="section.index === null" @click="section.index !== null && emit('focus',section.index)"><el-tag size="small" effect="plain" :type="section.index === null ? 'info' : section.filled ? 'success' : 'warning'">{{ section.label }} · {{ section.index === null ? '缺少' : section.filled ? '已填写' : '内容为空' }}</el-tag></el-button></DisabledHint></template><template v-else><span class="muted">未使用案例结构</span><DisabledHint :reason="(disabled) ? (disabledReason || '当前正文不可编辑，请先进入草稿编辑态') : ''"><el-button text size="small" :disabled="disabled" @click="emit('insert')">插入模板</el-button></DisabledHint></template></div></template>
<style scoped>.case-outline{display:flex;gap:4px;align-items:center;flex-wrap:wrap;padding:8px;background:var(--fs-surface-sunken);border:1px solid var(--fs-border);border-bottom:0;border-radius:6px 6px 0 0}.case-outline .el-button+.el-button{margin-left:0}</style>
