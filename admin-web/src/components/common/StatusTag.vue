<script setup lang="ts">
import { ElTag } from 'element-plus'
import { statusTone } from '../../status'
defineProps<{ status: string; label?: string }>()
</script>
<template><el-tag :type="statusTone(status)" effect="plain" size="small" disable-transitions><span class="status-dot" aria-hidden="true"></span>{{ label || status }}</el-tag></template>
<style scoped>.status-dot{display:inline-block;width:6px;height:6px;border-radius:50%;background:currentColor;margin-right:5px}.el-tag{border-radius:4px;max-width:100%;height:auto;min-height:22px;white-space:normal;overflow-wrap:anywhere}</style>
