<script setup lang="ts">
import DisabledHint from '../common/DisabledHint.vue'
import { nextTick, ref } from 'vue'
import { ElButton, ElDropdown, ElDropdownMenu, ElDropdownItem, ElTooltip } from 'element-plus'
defineProps<{ canEdit: boolean; hasArticle: boolean; canPublish: boolean; canSend: boolean; published: boolean; busy: boolean; verifying: boolean; activeAction: string; saveReason: string; publicationReason: string; sendReason: string; actions: { publish: boolean; schedule: boolean; cancel: boolean; withdraw: boolean } }>()
const emit = defineEmits<{ save: []; publication: [action: 'publish' | 'schedule' | 'cancel-publication' | 'withdraw']; send: [mode: 'immediate' | 'history'] }>()
const sendMenu = ref<InstanceType<typeof ElDropdown>>(), publishMenu = ref<InstanceType<typeof ElDropdown>>(), openMenu = ref<'send' | 'publish' | null>(null)
function trackMenu(name: 'send' | 'publish', visible: boolean) { if (visible) openMenu.value = name; else if (openMenu.value === name) openMenu.value = null }
function closeActionMenu(event: KeyboardEvent) {
  if (!openMenu.value) return
  event.preventDefault(); event.stopPropagation()
  const menu = openMenu.value === 'send' ? sendMenu.value : publishMenu.value, element = menu?.$el as HTMLElement | undefined
  const trigger = element?.querySelector<HTMLButtonElement>('.el-dropdown__caret-button') || element?.querySelector<HTMLButtonElement>('button')
  menu?.handleClose(); void nextTick(() => trigger?.focus())
}
</script>
<template>
  <div class="workbench-actions" aria-label="工作台操作" @keydown.esc="closeActionMenu">
    <div class="context-actions" aria-label="页面切换"><slot name="navigation" /></div>
    <div class="article-actions" aria-label="文章操作">
      <el-tooltip v-if="canEdit || !hasArticle" :content="busy ? '正在处理文章，请等待当前操作完成' : verifying ? '正在核验文章，请稍候' : saveReason || '保存当前草稿'" :trigger="['hover', 'focus']" :show-after="0" :hide-after="0" :enterable="false" placement="bottom">
        <span class="action-group save-group" :tabindex="busy || verifying || !!saveReason ? 0 : undefined" :aria-description="saveReason || undefined"><el-button :disabled="busy || verifying || !!saveReason" :loading="busy && activeAction === 'save'" @click="emit('save')">保存草稿</el-button></span>
      </el-tooltip>
      <el-tooltip :content="busy ? '正在处理文章，请等待当前操作完成' : verifying ? '正在核验文章，请稍候' : canSend && sendReason ? sendReason + '；仍可查看本人发送记录' : sendReason || '发送已发布正式版；接收人由上游后端配置，须人工确认'" :trigger="['hover', 'focus']" :show-after="0" :hide-after="0" :enterable="false" placement="bottom">
        <span class="action-group send-group" :tabindex="busy || verifying || !canSend ? 0 : undefined" :aria-description="sendReason || undefined"><el-dropdown placement="bottom-end" :max-height="360" popper-class="fire-action-menu" ref="sendMenu" @visible-change="trackMenu('send', $event)" trigger="click" :disabled="busy || verifying || !canSend" @command="emit('send', $event)"><el-button type="primary" plain :disabled="busy || verifying || !canSend">邑邑发送 <span aria-hidden="true">▾</span></el-button><template #dropdown><el-dropdown-menu @keydown.esc="closeActionMenu"><el-dropdown-item command="immediate" :disabled="!!sendReason"><DisabledHint :reason="sendReason" menu>立即邑邑发送</DisabledHint></el-dropdown-item><el-dropdown-item command="history" divided>发送记录</el-dropdown-item></el-dropdown-menu></template></el-dropdown></span>
      </el-tooltip>
      <el-tooltip :content="busy ? '正在处理文章，请等待当前操作完成' : verifying ? '正在核验文章，请稍候' : publicationReason || '发布已保存的当前版本；仍需二次确认'" :trigger="['hover', 'focus']" :show-after="0" :hide-after="0" :enterable="false" placement="bottom">
        <span class="action-group publication-group" :tabindex="busy || verifying || (!published ? !!publicationReason : !actions.withdraw) ? 0 : undefined" :aria-description="publicationReason || undefined">
          <el-dropdown placement="bottom-end" :max-height="360" popper-class="fire-action-menu" ref="publishMenu" @visible-change="trackMenu('publish', $event)" v-if="!published" split-button type="primary" trigger="click" :disabled="busy || verifying || !!publicationReason" @click="emit('publication', 'publish')" @command="emit('publication', $event)">发布<template #dropdown><el-dropdown-menu @keydown.esc="closeActionMenu"><el-dropdown-item command="schedule" :disabled="!actions.schedule"><DisabledHint :reason="(!actions.schedule) ? (publicationReason || (!hasArticle ? '请先保存草稿，再预约发布' : '已有发布预约，请先取消原预约后重新设置时间')) : ''" menu>定时发布</DisabledHint></el-dropdown-item><el-dropdown-item v-if="actions.cancel" command="cancel-publication" divided>取消发布</el-dropdown-item></el-dropdown-menu></template></el-dropdown>
          <el-dropdown placement="bottom-end" :max-height="360" popper-class="fire-action-menu" ref="publishMenu" @visible-change="trackMenu('publish', $event)" v-else trigger="click" :disabled="busy || verifying || !actions.withdraw" @command="emit('publication', $event)"><el-button type="primary" :disabled="busy || verifying || !actions.withdraw">已发布 <span aria-hidden="true">▾</span></el-button><template #dropdown><el-dropdown-menu @keydown.esc="closeActionMenu"><el-dropdown-item command="withdraw">撤回发布</el-dropdown-item></el-dropdown-menu></template></el-dropdown>
        </span>
      </el-tooltip>
    </div>
  </div>
</template>
<style scoped>
.workbench-actions,.context-actions,.article-actions{display:flex;align-items:center;gap:8px;flex-wrap:nowrap;min-width:0}
.workbench-actions{max-width:100%}
.context-actions{flex:none}
.article-actions{border-left:1px solid var(--fs-border);padding-left:12px;margin-left:4px;flex:none}
.action-group{display:inline-flex;flex:none}.action-group :deep(:disabled){pointer-events:none}.action-group:focus-visible{outline:2px solid var(--fs-primary);outline-offset:2px;border-radius:4px}
.workbench-actions :deep(.el-button+.el-button){margin-left:0}
.workbench-actions :deep(.el-button-group .el-button+.el-button){margin-left:-1px}
.workbench-actions :deep(.el-dropdown__caret-button){padding-inline:8px}
@media(max-width:700px){.workbench-actions{width:100%;overflow-x:auto;overflow-y:hidden;padding:3px 0 7px;scrollbar-width:thin}.workbench-actions,.context-actions,.article-actions{gap:6px}.article-actions{padding-left:8px;margin-left:2px}.workbench-actions :deep(.el-button){padding:8px 10px;min-height:34px}.workbench-actions :deep(.el-dropdown__caret-button){padding-inline:6px}}
</style>
