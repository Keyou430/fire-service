<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { ElButton, ElDropdown, ElDropdownItem, ElDropdownMenu, ElTabPane, ElTabs } from 'element-plus'
import { moveNavigation, orderNavigation, readNavigationOrder, type NavigationItem } from './navigation'
const props = defineProps<{ items: NavigationItem[]; modelValue: string; storageKey: string; beforeLeave: () => Promise<boolean> }>()
const emit = defineEmits<{ 'update:modelValue': [key: string] }>()
const dropdown = ref<InstanceType<typeof ElDropdown>>(), moreButton = ref<InstanceType<typeof ElButton>>(), menuVisible = ref(false)
const menu = ref<InstanceType<typeof ElDropdownMenu>>()
const root = ref<HTMLElement>(), order = ref<string[]>([]), editing = ref(false), changing = ref(false), message = ref('')
const offset = ref(0), maximum = ref(0), dragged = ref(''), before = ref<string | null | undefined>(), ghostX = ref(0), ghostY = ref(0)
const items = computed(() => orderNavigation(props.items, order.value))
const currentIndex = computed(() => items.value.findIndex(item => item.key === props.modelValue))
const scrollPercent = computed(() => maximum.value > 0 ? Math.round(offset.value / maximum.value * 100) : 0)
let resizeObserver: ResizeObserver | undefined, mutationObserver: MutationObserver | undefined, menuObserver: MutationObserver | undefined
let gesture: { key: string; id: number; x: number; y: number; handle: HTMLElement; width: number; timer?: ReturnType<typeof setTimeout> } | undefined
function tabElements() { return [...(root.value?.querySelectorAll<HTMLElement>('.el-tabs__item') || [])] }
function itemKey(element: HTMLElement) { return element.querySelector<HTMLElement>('[data-navigation-key]')?.dataset.navigationKey }
function measure() {
  const viewport = root.value?.querySelector<HTMLElement>('.el-tabs__nav-scroll'), list = root.value?.querySelector<HTMLElement>('.el-tabs__nav')
  if (!viewport || !list) return
  maximum.value = Math.max(0, list.scrollWidth - viewport.clientWidth)
  offset.value = Math.min(maximum.value, Math.max(0, viewport.getBoundingClientRect().left - list.getBoundingClientRect().left))
}
async function canChange() {
  if (changing.value || dragged.value) return false
  changing.value = true
  try { return await props.beforeLeave() } finally { changing.value = false }
}
function select(key: string | number) { if (props.items.some(item => item.key === key)) emit('update:modelValue', String(key)) }
async function choose(key: string) {
  if (key === props.modelValue || !props.items.some(item => item.key === key)) return
  if (await canChange()) select(key)
}
async function saveOrder(next: string[], text: string) {
  const previous = new Map(tabElements().map(element => [itemKey(element), element.getBoundingClientRect().left]))
  order.value = next
  try { localStorage.setItem(props.storageKey, JSON.stringify({ version: 1, order: next })); message.value = text + '，仅保存在本机，不改变文章顺序' }
  catch { message.value = text + '；浏览器无法保存偏好，刷新后将恢复默认' }
  await nextTick(); await nextTick()
  if (!matchMedia('(prefers-reduced-motion: reduce)').matches) {
    for (const element of tabElements()) {
      const left = previous.get(itemKey(element)), delta = left === undefined ? 0 : left - element.getBoundingClientRect().left
      if (delta) element.animate?.([{ transform: `translateX(${delta}px)` }, { transform: 'translateX(0)' }], { duration: 160, easing: 'ease-out' })
    }
  }
  measure()
}
function move(key: string, direction: number) {
  const values = items.value, index = values.findIndex(item => item.key === key), target = index + direction
  if (changing.value || index < 0 || target < 0 || target >= values.length) return
  void saveOrder(moveNavigation(props.items, order.value, key, direction < 0 ? values[target]!.key : values[target + 1]?.key || null), `已将${values[index]!.label}移至第${target + 1}位`)
}
function command(value: string) {
  if (value === 'edit') { editing.value = !editing.value; cancelDrag(); message.value = editing.value ? '拖动标签手柄，或使用方向键及更多菜单调整；仅影响本机标签顺序' : '已结束标签整理' }
  else if (value === 'left') move(props.modelValue, -1)
  else if (value === 'right') move(props.modelValue, 1)
  else if (value === 'reset') { cancelDrag(); void saveOrder(props.items.map(item => item.key), '已恢复默认标签顺序') }
  else void choose(value)
}
function cancelDrag() {
  if (gesture) { clearTimeout(gesture.timer); try { if (gesture.handle.hasPointerCapture?.(gesture.id)) gesture.handle.releasePointerCapture(gesture.id) } catch { /* Pointer may already be released. */ } }
  gesture = undefined; dragged.value = ''; before.value = undefined
}
function startDrag() {
  if (!gesture || !editing.value || !props.items.some(item => item.key === gesture!.key)) return
  clearTimeout(gesture.timer); dragged.value = gesture.key; before.value = gesture.key
  message.value = '已拿起标签；放到插入线处，按Esc取消'
}
function pointerDown(event: PointerEvent, key: string) {
  if (!editing.value || changing.value || event.button !== 0) return
  cancelDrag()
  const handle = event.currentTarget as HTMLElement
  gesture = { key, id: event.pointerId, x: event.clientX, y: event.clientY, handle, width: handle.closest('.el-tabs__item')?.getBoundingClientRect().width || 120 }
  ghostX.value = event.clientX; ghostY.value = event.clientY
  handle.setPointerCapture?.(event.pointerId)
  if (event.pointerType === 'touch') gesture.timer = setTimeout(startDrag, 220)
}
function pointerMove(event: PointerEvent) {
  if (!gesture || gesture.id !== event.pointerId) return
  ghostX.value = event.clientX; ghostY.value = event.clientY
  if (!dragged.value && Math.hypot(event.clientX - gesture.x, event.clientY - gesture.y) >= 6) {
    if (event.pointerType === 'touch') { cancelDrag(); return }
    startDrag()
  }
  if (!dragged.value) return
  const viewport = root.value?.querySelector<HTMLElement>('.el-tabs__nav-scroll')?.getBoundingClientRect()
  if (!viewport || event.clientX < viewport.left || event.clientX > viewport.right || event.clientY < viewport.top - 12 || event.clientY > viewport.bottom + 12) { before.value = undefined; return }
  const target = tabElements().find(element => itemKey(element) !== dragged.value && event.clientX < element.getBoundingClientRect().left + element.getBoundingClientRect().width / 2)
  before.value = target ? itemKey(target) : null
}
function pointerUp(event: PointerEvent) {
  if (!gesture || gesture.id !== event.pointerId) return
  const key = dragged.value, target = before.value
  cancelDrag()
  if (key && target !== undefined && key !== target) void saveOrder(moveNavigation(props.items, order.value, key, target), '标签顺序已调整')
}
function closeMenu(event: KeyboardEvent) {
  event.preventDefault(); event.stopPropagation()
  const popper = menu.value?.$el?.closest('.el-popper') as HTMLElement | null
  menuObserver?.disconnect()
  if (popper) {
    // Element Plus 在隐藏动画结束后仍会调整焦点，需等它完成后再恢复。
    menuObserver = new MutationObserver(() => {
      if (popper.getAttribute('aria-hidden') !== 'true') return
      menuObserver?.disconnect(); menuObserver = undefined
      if (document.activeElement === document.body || popper.contains(document.activeElement)) moreButton.value?.$el?.focus()
    })
    menuObserver.observe(popper, { attributes: true, attributeFilter: ['aria-hidden'] })
  }
  dropdown.value?.handleClose()
}
function menuVisibilityChanged(visible: boolean) {
  menuVisible.value = visible
  if (visible) { menuObserver?.disconnect(); menuObserver = undefined }
}
function escape(event: KeyboardEvent) { if (dragged.value || gesture) { event.preventDefault(); event.stopPropagation(); cancelDrag(); message.value = '已取消拖动，标签顺序未改变' } else if (menuVisible.value) closeMenu(event) }
watch(() => [props.storageKey, ...props.items.map(item => item.key)], () => { cancelDrag(); editing.value = false; message.value = ''; order.value = readNavigationOrder(props.storageKey, props.items) }, { immediate: true })
watch(() => [props.modelValue, ...order.value], () => nextTick(measure), { flush: 'post' })
onMounted(async () => {
  await nextTick()
  resizeObserver = new ResizeObserver(measure)
  for (const element of root.value?.querySelectorAll('.el-tabs__nav-scroll,.el-tabs__nav') || []) resizeObserver.observe(element)
  mutationObserver = new MutationObserver(measure)
  const list = root.value?.querySelector('.el-tabs__nav')
  if (list) mutationObserver.observe(list, { attributes: true, attributeFilter: ['style'] })
  measure()
})
onBeforeUnmount(() => { cancelDrag(); resizeObserver?.disconnect(); mutationObserver?.disconnect(); menuObserver?.disconnect() })
</script>
<template>
  <div ref="root" class="top-navigation-control" :class="{ 'is-arranging': editing, 'is-dragging': !!dragged }" @pointermove="pointerMove" @pointerup="pointerUp" @pointercancel="cancelDrag" @keydown.esc="escape" @transitionend="measure">
    <el-tabs :model-value="modelValue" :before-leave="canChange" class="global-navigation" aria-label="管理菜单" @update:model-value="select">
      <el-tab-pane v-for="item in items" :key="item.key" :name="item.key" :disabled="changing">
        <template #label><span class="navigation-label" :data-navigation-key="item.key" :class="{ 'is-held': dragged === item.key, 'drop-before': dragged && before === item.key, 'drop-after': dragged && before === null && item.key === items[items.length - 1]?.key }"><button v-if="editing" type="button" class="navigation-handle" :aria-label="'调整' + item.label + '顺序，左右方向键可移动'" title="拖动排序；左右方向键移动；Esc取消" @pointerdown.stop.prevent="pointerDown($event, item.key)" @click.stop.prevent @keydown.left.stop.prevent="move(item.key, -1)" @keydown.right.stop.prevent="move(item.key, 1)">⠿</button>{{ item.label }}</span></template>
      </el-tab-pane>
    </el-tabs>
    <div class="navigation-tools"><span class="navigation-count" aria-label="当前标签位置">{{ currentIndex + 1 }} / {{ items.length }}</span><el-dropdown ref="dropdown" trigger="click" placement="bottom-end" @visible-change="menuVisibilityChanged" :max-height="360" :disabled="changing" popper-class="fire-action-menu" @command="command"><el-button ref="moreButton" text aria-label="更多导航操作" :disabled="changing">···</el-button><template #dropdown><el-dropdown-menu ref="menu" @keydown.esc="closeMenu"><el-dropdown-item v-for="item in items" :key="item.key" :command="item.key">{{ item.key === modelValue ? '✓ ' : '' }}{{ item.label }}</el-dropdown-item><el-dropdown-item command="edit" divided>{{ editing ? '完成标签整理' : '整理标签顺序' }}</el-dropdown-item><el-dropdown-item v-if="editing" command="left" :disabled="currentIndex <= 0">当前标签向左移</el-dropdown-item><el-dropdown-item v-if="editing" command="right" :disabled="currentIndex >= items.length - 1">当前标签向右移</el-dropdown-item><el-dropdown-item v-if="editing" command="reset">恢复默认顺序</el-dropdown-item></el-dropdown-menu></template></el-dropdown></div>
    <div v-if="maximum > 1" class="navigation-progress" role="progressbar" aria-label="顶部菜单横向滚动位置" :aria-valuemin="0" :aria-valuemax="100" :aria-valuenow="scrollPercent"><span :style="{ width: scrollPercent + '%' }" /></div>
    <span class="navigation-announcement" role="status">{{ message }}</span>
    <Teleport to="body"><div v-if="dragged" class="navigation-ghost" aria-hidden="true" :style="{ left: ghostX + 12 + 'px', top: ghostY + 12 + 'px' }">{{ items.find(item => item.key === dragged)?.label }}</div></Teleport>
  </div>
</template>
<style scoped>
.top-navigation-control{display:flex;align-items:center;position:relative;flex:1;min-width:0;gap:8px}.global-navigation{flex:1;min-width:0;--el-tabs-header-height:64px}.global-navigation :deep(.el-tabs__header){margin:0}.global-navigation :deep(.el-tabs__nav-wrap::after){height:0}.global-navigation :deep(.el-tabs__content){display:none}.global-navigation :deep(.el-tabs__item){padding-inline:14px}.navigation-label{display:inline-flex;align-items:center;position:relative;gap:4px;min-height:44px}.navigation-tools{display:flex;align-items:center;gap:4px;flex:none}.navigation-tools :deep(.el-button){min-width:44px;min-height:44px;padding:6px;font-size:20px}.navigation-count{font-size:11px;color:var(--fs-text-3);white-space:nowrap;font-variant-numeric:tabular-nums}.navigation-handle{width:28px;height:44px;border:0;background:transparent;color:var(--fs-text-3);cursor:grab;touch-action:none;font-size:20px}.navigation-handle:hover,.navigation-handle:focus-visible{color:var(--fs-primary);background:var(--fs-primary-soft);border-radius:4px}.is-held{opacity:.4}.is-dragging :deep(.el-tabs__item){user-select:none}.drop-before:before,.drop-after:after{content:'';position:absolute;top:7px;bottom:7px;width:3px;background:var(--fs-primary);border-radius:3px}.drop-before:before{left:-8px}.drop-after:after{right:-8px}.navigation-progress{height:3px;position:absolute;bottom:1px;left:0;right:0;border-radius:3px;background:var(--fs-divider);overflow:hidden}.navigation-progress span{display:block;height:100%;background:var(--fs-primary)}.navigation-announcement{position:absolute;width:1px;height:1px;overflow:hidden;clip-path:inset(50%);white-space:nowrap}.navigation-ghost{position:fixed;z-index:4000;pointer-events:none;padding:10px 14px;max-width:240px;border:1px solid var(--fs-primary-border);border-radius:8px;background:var(--fs-surface);box-shadow:var(--fs-shadow-3);color:var(--fs-primary);font-size:13px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}@media(max-width:700px){.global-navigation{--el-tabs-header-height:44px}.global-navigation :deep(.el-tabs__item){padding-inline:10px}.navigation-tools{gap:0}.navigation-count{display:none}}@media(min-width:701px) and (max-height:650px){.global-navigation{--el-tabs-header-height:52px}}
</style>
