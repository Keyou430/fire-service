<script setup lang="ts">
import DisabledHint from '../common/DisabledHint.vue'
import { nextTick, ref } from 'vue'
import { ElButton, ElForm, ElFormItem, ElInput, ElSelect, ElOption, ElTag } from 'element-plus'
import type { ArticleInput } from '../../api'
const props = defineProps<{ modelValue: ArticleInput; editable: boolean; disabledReason?: string; chosen: boolean; saveAttempted: boolean; collapsible?: boolean }>()
const emit = defineEmits<{ 'update:modelValue': [value: ArticleInput]; collapse: [] }>()
const titleInput = ref<InstanceType<typeof ElInput>>()
function update(field: keyof ArticleInput, value: string) { emit('update:modelValue', { ...props.modelValue, [field]: value }) }
async function focusTitle() { await nextTick(); titleInput.value?.focus() }
defineExpose({ focusTitle })
</script>
<template>
  <section class="article-properties" aria-label="文章属性">
    <header class="properties-heading"><h2>文章属性</h2><el-button v-if="collapsible" text size="small" aria-label="折叠文章属性" @click="emit('collapse')">折叠 ‹</el-button></header>
    <el-form label-position="top" @submit.prevent>
      <el-form-item label="分类">
        <el-select v-if="editable && chosen" :model-value="modelValue.kind" aria-label="文章分类" @update:model-value="update('kind', String($event))"><el-option label="消防资讯" value="news" /><el-option label="固定宣导" value="notice" /></el-select>
        <el-tag v-else effect="plain">{{ chosen ? modelValue.kind === 'notice' ? '固定宣导' : '消防资讯' : '尚未选择分类' }}</el-tag>
      </el-form-item>
      <el-form-item label="标题" :error="saveAttempted && !modelValue.title.trim() ? '请填写标题' : ''">
        <DisabledHint :reason="(!editable) ? (disabledReason || '当前内容不可编辑，请核对权限与草稿状态') : ''" block><el-input ref="titleInput" :model-value="modelValue.title" type="textarea" :autosize="{ minRows: 3, maxRows: 10 }" :disabled="!editable" :maxlength="200" show-word-limit placeholder="请输入文章标题" aria-label="文章标题" @update:model-value="update('title', $event)" /></DisabledHint>
      </el-form-item>
      <el-form-item label="摘要">
        <DisabledHint :reason="(!editable) ? (disabledReason || '当前内容不可编辑，请核对权限与草稿状态') : ''" block><el-input :model-value="modelValue.summary" type="textarea" :autosize="{ minRows: 5, maxRows: 12 }" :disabled="!editable" :maxlength="1000" show-word-limit placeholder="可选：简要说明文章内容" aria-label="文章摘要" @update:model-value="update('summary', $event)" /></DisabledHint>
      </el-form-item>
    </el-form>
  </section>
</template>
<style scoped>
.article-properties{height:100%;min-height:0;overflow:auto;padding:12px 16px;background:var(--fs-surface-sunken);border:1px solid var(--fs-border);border-radius:8px;scrollbar-gutter:stable}
.properties-heading{display:flex;align-items:center;justify-content:space-between;gap:8px;margin-bottom:20px}
.properties-heading h2{margin:0;font-size:14px;line-height:28px}
.article-properties .el-form{margin:0}
.article-properties .el-form-item{margin-bottom:24px}
.article-properties :deep(.el-select){width:100%}
.article-properties :deep(.el-textarea__inner){font-size:14px;line-height:1.75;padding-bottom:24px}
.article-properties :deep(.el-input__count){bottom:4px;background:transparent}
</style>
