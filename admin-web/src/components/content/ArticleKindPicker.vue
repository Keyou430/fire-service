<script setup lang="ts">
import DisabledHint from '../common/DisabledHint.vue'
import { ElButton } from 'element-plus'
import type { ArticleInput } from '../../api'
defineProps<{ disabled?: boolean; disabledReason?: string }>()
const emit = defineEmits<{ choose: [kind: ArticleInput['kind']] }>()
</script>
<template>
  <div class="kind-options" aria-label="选择文章分类">
    <DisabledHint :reason="(disabled) ? (disabledReason || '当前内容不可编辑，请核对权限与草稿状态') : ''"><el-button class="kind-card" :disabled="disabled" aria-label="新建消防资讯" @click="emit('choose', 'news')"><span><strong>消防资讯</strong><small>发布消防资讯、案例与安全提示</small></span></el-button></DisabledHint>
    <DisabledHint :reason="(disabled) ? (disabledReason || '当前内容不可编辑，请核对权限与草稿状态') : ''"><el-button class="kind-card" :disabled="disabled" aria-label="新建固定宣导" @click="emit('choose', 'notice')"><span><strong>固定宣导</strong><small>维护长期展示的日常消防注意事项</small></span></el-button></DisabledHint>
  </div>
</template>
<style scoped>
.kind-options{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:16px;width:100%}
.kind-card{height:auto;min-height:116px;width:100%;padding:20px 16px;white-space:normal;text-align:left;justify-content:flex-start;background:var(--fs-surface)}
.kind-card+.kind-card{margin-left:0}
.kind-card strong,.kind-card small{display:block}
.kind-card strong{font-size:16px;line-height:26px;color:var(--fs-text-1)}
.kind-card small{margin-top:8px;font-size:12px;line-height:20px;color:var(--fs-text-3)}
@media(max-width:500px){.kind-options{grid-template-columns:1fr;gap:10px}.kind-card{min-height:92px;padding:14px 16px}}
</style>
