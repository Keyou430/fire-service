<script setup lang="ts">
import DisabledHint from '../common/DisabledHint.vue'
import { nextTick, ref, useId } from 'vue'
import { ElButton, ElForm, ElFormItem, ElInput, ElSelect, ElOption, ElTag } from 'element-plus'
import type { ArticleInput } from '../../api'
const props = defineProps<{ modelValue: ArticleInput; editable: boolean; disabledReason?: string; chosen: boolean; saveAttempted: boolean; collapsible?: boolean }>()
const emit = defineEmits<{ 'update:modelValue': [value: ArticleInput]; collapse: [] }>()
const titleInput = ref<InstanceType<typeof ElInput>>(), section = ref<'main' | 'summary' | null>('main'), id = useId()
function update(field: keyof ArticleInput, value: string) { emit('update:modelValue', { ...props.modelValue, [field]: value }) }
function toggle(value: 'main' | 'summary') { section.value = section.value === value ? null : value }
async function focusTitle() { section.value = 'main'; await nextTick(); titleInput.value?.focus() }
defineExpose({ focusTitle })
</script>
<template>
  <section class="article-properties" aria-label="文章属性">
    <header class="properties-heading"><h2>文章属性</h2><el-button v-if="collapsible" text size="small" aria-label="折叠文章属性" @click="emit('collapse')">折叠 ‹</el-button></header>
    <p class="muted">发布及邑邑发送：标题、标签与正文文本合计最多1000个Unicode码点，不自动拆分。正文最多一个附件（图片或视频二选一）；邑邑发送为文本＋单个附件，无附件则仅发送文本。</p>
    <el-form label-position="top" @submit.prevent>
      <h3 class="property-section-heading"><button :id="id + '-main-button'" type="button" :aria-expanded="section === 'main'" :aria-controls="id + '-main'" @click="toggle('main')"><span aria-hidden="true" class="section-chevron" :class="{ expanded: section === 'main' }">›</span>基本信息<span class="section-hint">分类与标题</span></button></h3>
      <div :id="id + '-main'" class="property-section" :class="{ 'is-open': section === 'main' }" :aria-hidden="section !== 'main' || undefined" :inert="section !== 'main' || undefined" :aria-labelledby="id + '-main-button'"><div class="property-section-content">
        <el-form-item label="分类">
          <el-select v-if="editable && chosen" :model-value="modelValue.kind" aria-label="文章分类" @update:model-value="update('kind', String($event))"><el-option label="消防资讯" value="news" /><el-option label="固定宣导" value="notice" /></el-select>
          <el-tag v-else effect="plain">{{ chosen ? modelValue.kind === 'notice' ? '固定宣导' : '消防资讯' : '尚未选择分类' }}</el-tag>
        </el-form-item>
        <el-form-item label="标题" :error="saveAttempted && !modelValue.title.trim() ? '请填写标题' : ''">
          <DisabledHint :reason="(!editable) ? (disabledReason || '当前内容不可编辑，请核对权限与草稿状态') : ''" block><el-input ref="titleInput" :model-value="modelValue.title" type="textarea" :autosize="{ minRows: 3, maxRows: 10 }" :disabled="!editable" :maxlength="200" show-word-limit placeholder="请输入文章标题" aria-label="文章标题" @update:model-value="update('title', $event)" /></DisabledHint>
        </el-form-item>
      </div></div>
      <h3 class="property-section-heading"><button :id="id + '-summary-button'" type="button" :aria-expanded="section === 'summary'" :aria-controls="id + '-summary'" @click="toggle('summary')"><span aria-hidden="true" class="section-chevron" :class="{ expanded: section === 'summary' }">›</span>摘要说明<span class="section-hint">{{ modelValue.summary ? '已填写' : '选填' }}</span></button></h3>
      <div :id="id + '-summary'" class="property-section" :class="{ 'is-open': section === 'summary' }" :aria-hidden="section !== 'summary' || undefined" :inert="section !== 'summary' || undefined" :aria-labelledby="id + '-summary-button'"><div class="property-section-content">
        <el-form-item label="摘要">
          <DisabledHint :reason="(!editable) ? (disabledReason || '当前内容不可编辑，请核对权限与草稿状态') : ''" block><el-input :model-value="modelValue.summary" type="textarea" :autosize="{ minRows: 5, maxRows: 12 }" :disabled="!editable" :maxlength="1000" show-word-limit placeholder="可选：简要说明文章内容" aria-label="文章摘要" @update:model-value="update('summary', $event)" /></DisabledHint>
        </el-form-item>
      </div></div>
    </el-form>
  </section>
</template>
<style scoped>
.article-properties{height:100%;min-height:0;overflow:auto;padding:12px 16px;background:var(--fs-surface-sunken);border:1px solid var(--fs-border);border-radius:8px;scrollbar-gutter:stable}.properties-heading{display:flex;align-items:center;justify-content:space-between;gap:8px;margin-bottom:12px}.properties-heading h2{margin:0;font-size:14px;line-height:28px}.properties-heading :deep(.el-button){min-height:44px}.article-properties .el-form{margin:0}.article-properties .el-form-item{margin-bottom:20px}.article-properties :deep(.el-select){width:100%}.article-properties :deep(.el-textarea__inner){font-size:14px;line-height:1.75;padding-bottom:24px}.article-properties :deep(.el-input__count){bottom:4px;background:transparent}.property-section-heading{margin:0;border-bottom:1px solid var(--fs-border);font-size:13px}.property-section-heading button{display:flex;align-items:center;gap:8px;width:100%;min-height:44px;padding:8px 2px;border:0;background:transparent;text-align:left;color:var(--fs-text-1);cursor:pointer;font-weight:600}.property-section-heading button:hover{color:var(--fs-primary)}.section-hint{margin-left:auto;font-size:11px;font-weight:400;color:var(--fs-text-3)}.section-chevron{font-size:20px;transition:transform var(--fs-motion-base) var(--fs-motion-ease)}.section-chevron.expanded{transform:rotate(90deg)}.property-section{display:grid;grid-template-rows:0fr;visibility:hidden;transition:grid-template-rows var(--fs-motion-slow) var(--fs-motion-ease),visibility var(--fs-motion-slow)}.property-section.is-open{grid-template-rows:1fr;visibility:visible}.property-section-content{min-height:0;overflow:hidden}.property-section-content>.el-form-item:first-child{padding-top:16px}
</style>
