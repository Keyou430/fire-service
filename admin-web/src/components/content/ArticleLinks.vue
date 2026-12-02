<script setup lang="ts">
import { ref, watch } from 'vue'
import { ElAlert, ElSelect, ElOption } from 'element-plus'
import { api, json, type Article } from '../../api'
import type { components } from '../../api.generated'
import { dateText } from '../../schedule'
type Links = components['schemas']['ArticleLinksView']
const props = defineProps<{ article: Article | null; editable: boolean }>()
const emit = defineEmits<{ dirty: [value: boolean] }>()
const links = ref<Links | null>(null), options = ref<{ id: string; title: string }[]>([]), selected = ref<string[]>([])
const loading = ref(false), error = ref(''), changed = ref(false)
let generation = 0, loadedId: string | undefined
watch(() => [props.article?.id, props.article?.status, props.article?.publicationVersion], async () => {
  if (changed.value && props.article?.id === loadedId && props.article?.status === 'draft') return
  loadedId = props.article?.id
  const request = ++generation
  links.value = null; selected.value = []; error.value = ''; changed.value = false; emit('dirty', false)
  if (!props.article) return
  loading.value = true
  try {
    const value = await api<Links>('/articles/' + props.article.id + '/links')
    if (request !== generation) return
    if (!Array.isArray(value.notices)) throw new Error('关联信息格式不完整，请刷新后核对')
    const candidates = props.editable ? (await api<{ items: { id: string; title: string }[] }>('/notice-options')).items : []
    if (request !== generation) return
    if (!Array.isArray(candidates)) throw new Error('固定宣导列表格式不完整，请刷新后核对')
    links.value = value; selected.value = [...(value.noticeIds || [])]; options.value = candidates
  } catch (failure) { if (request === generation) error.value = (failure as Error).message }
  finally { if (request === generation) loading.value = false }
}, { immediate: true })
function edit() { changed.value = true; emit('dirty', true) }
async function save(article: Article): Promise<Article> {
  if (!changed.value) return article
  if (error.value || loading.value) throw new Error('关联信息尚未可靠加载，请刷新后保存')
  const value = await api<Article>('/articles/' + article.id + '/links', json('PUT', { revision: article.revision, publicationVersion: article.publicationVersion, noticeIds: selected.value }))
  changed.value = false; emit('dirty', false)
  return value
}
defineExpose({ save })
</script>
<template><section v-if="article" class="article-links" aria-label="天气来源与关联宣导"><h3>来源与固定宣导</h3><p v-if="loading" role="status">正在核验关联…</p><el-alert v-if="error" :title="error" type="error" :closable="false" /><template v-if="links"><div v-if="links.weather"><p>{{ links.weather.source }} · {{ links.weather.region }}<br>{{ links.weather.title }}</p><p class="muted">适用 {{ dateText(links.weather.validFrom) }} 至 {{ dateText(links.weather.expiresAt) }}<br>获取 {{ dateText(links.weather.capturedAt) }}</p><el-alert v-if="links.weather.reason" :title="links.weather.reason" type="warning" :closable="false" /></div><label v-if="editable">关联已发布固定宣导<el-select v-model="selected" aria-label="关联固定宣导" multiple filterable :disabled="loading || !!error" placeholder="可选；随草稿保存" @change="edit"><el-option v-for="item in options.filter(value => value.id !== article?.id)" :key="item.id" :label="item.title" :value="item.id" /></el-select></label><p v-if="changed" class="muted">关联选择尚未保存，请点击工作台“保存草稿”。</p><p v-for="(notice, index) in links.notices" :key="notice.id || index">{{ notice.title }}<span v-if="!notice.available">：{{ notice.reason }}</span></p></template></section></template>
<style scoped>.article-links{padding:12px 16px;border:1px solid var(--fs-border);border-radius:8px;background:var(--fs-surface-sunken);overflow-wrap:anywhere}.article-links h3{margin:0 0 8px;font-size:14px}.article-links p{font-size:13px;line-height:1.7}.article-links :deep(.el-select){width:100%;margin-top:8px}</style>
