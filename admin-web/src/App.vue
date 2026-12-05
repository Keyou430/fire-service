<script setup lang="ts">
import { ElAlert, ElButton, ElSkeleton } from 'element-plus'
import { ref, onMounted, defineAsyncComponent } from 'vue'
import StatusTag from './components/common/StatusTag.vue'
import TopNavigation from './components/layout/TopNavigation.vue'
import ManualYiyiStatus from './components/ManualYiyiStatus.vue'
import { api, setCsrf, type Session, type Integrations } from './api'
const ContentView = defineAsyncComponent(() => import('./views/ContentView.vue'))
const FloorView = defineAsyncComponent(() => import('./views/FloorView.vue'))
const WeatherView = defineAsyncComponent(() => import('./views/WeatherView.vue'))
const RuntimeView = defineAsyncComponent(() => import('./views/RuntimeView.vue'))
const session = ref<Session | null>(null), status = ref<Integrations | null>(null), loading = ref(true), error = ref(''), page = ref('content')
const initialArticleId = ref<string>(), contentWorkspace = ref<{ canLeave: () => Promise<boolean> }>()
function draftScope(identity: Session) {
  return 'fire-admin:new-drafts:v1:' + encodeURIComponent(identity.organization) + ':' + encodeURIComponent(identity.subjectId)
}
function openWeatherArticle(id: string) { initialArticleId.value = id; page.value = 'content' }
async function beforePageLeave() { return page.value !== 'content' || !contentWorkspace.value || await contentWorkspace.value.canLeave() }
async function refreshContentSession(purpose: 'edit' | 'image' = 'edit') {
  const previous = session.value
  const latest = await api<Session>('/session')
  if (!previous || latest.subjectId !== previous.subjectId || latest.organization !== previous.organization) {
    throw new Error('当前登录账号或单位已改变，请从原入口登录原账号后重试')
  }
  session.value = latest
  setCsrf(latest.csrfToken)
  if (purpose === 'edit' && !latest.permissions.includes('fire.content.edit')) throw new Error('当前账号已无草稿编辑权限')
}
const navigation = [ { key: 'content', label: '资讯与固定宣导', permission: 'fire.content.edit' }, { key: 'weather', label: '天气预警处理', permission: 'fire.weather.review' }, { key: 'floor', label: '楼层图纸历史', permission: 'fire.map.manage' }, { key: 'runtime', label: '运行监测', permission: '' }, { key: 'integrations', label: '接入状态', permission: '' } ]
function visible(item: typeof navigation[number]) { return item.key === 'runtime' ? session.value?.permissions.some(p => ['fire.content.publish','fire.weather.review'].includes(p)) : !item.permission || session.value?.permissions.includes(item.permission) || item.key === 'content' && session.value?.permissions.some(p => ['fire.content.publish', 'fire.content.send'].includes(p)) }
async function load() { loading.value = true; error.value = ''; try { session.value = await api<Session>('/session'); setCsrf(session.value.csrfToken); status.value = await api<Integrations>('/integrations'); page.value = new URLSearchParams(location.search).get('page') === 'weather' && session.value.permissions.includes('fire.weather.review') ? 'weather' : navigation.find(visible)?.key || 'integrations' } catch (failure) { session.value = null; setCsrf(''); error.value = (failure as Error).message } finally { loading.value = false } }
onMounted(load)
</script>
<template>
  <div class="admin-shell" :class="{ 'content-shell': !!session && page === 'content' }">
    <header class="topbar"><a href="/admin/" class="brand"><span class="brand-icon">消</span><span>消防安全管理<small>白大菜 · 独立管理后台</small></span></a><TopNavigation v-if="session" v-model="page" :items="navigation.filter(visible)" :before-leave="beforePageLeave" :storage-key="'fire-admin:tabs:v1:' + encodeURIComponent(session.organization) + ':' + encodeURIComponent(session.subjectId)" /><div v-if="session" class="identity">{{ session.subjectId }}<span>数管身份 · {{ session.organization }}</span></div></header>
    <main v-if="loading" class="login-panel" aria-live="polite"><p>正在核验数管身份与权限…</p><el-skeleton :rows="3" animated /></main>
    <main v-else-if="!session" class="login-panel"><span class="eyebrow">统一身份入口</span><h1>从数管进入消防后台</h1><p>编辑资讯、管理楼层图纸，管理发布状态并处理天气预警。</p><el-alert :title="error || '请使用数管授予的身份与权限'" type="warning" :closable="false" /><p class="muted">数管单点登录资料尚未接入时，不提供本地管理员账号或演示登录。</p><div class="actions"><a class="primary-link" href="/auth/shuguan/start">通过数管授权进入</a><el-button @click="load">重新核验</el-button></div></main>
    <div v-else class="workspace top-navigation"><main class="main-content" :class="{ 'workspace-page': page === 'content' || page === 'floor' || page === 'weather' }">
      <ContentView v-if="page === 'content'" ref="contentWorkspace" :key="draftScope(session)" :recovery-key="draftScope(session)" :initial-article-id="initialArticleId" :permissions="session.permissions" :refresh-session="refreshContentSession" />
      <WeatherView v-else-if="page === 'weather'" :permissions="session.permissions" @open-article="openWeatherArticle" />
      <FloorView v-else-if="page === 'floor'" />
      <RuntimeView v-else-if="page === 'runtime'" :permissions="session.permissions" />

      <section v-else class="panel"><h2>外部接口状态</h2><p class="muted">接口预留不等于已接入，数据失败或未知不能显示无风险。</p><dl class="status-grid"><template v-for="(value,key) in status" :key="key"><dt>{{ ({ identity: '数管身份权限', externalWeather: '外部实时天气', shuguanNotifications: '数管管理员通知' } as Record<string,string>)[key] }}</dt><dd><StatusTag :status="value" :label="value === 'connected' ? '已接入' : value === 'configured' ? '已配置，采集状态见天气页面' : value === 'invalid_config' ? '配置无效' : value === 'disabled' ? '天气采集已暂停' : '接口待提供 / 未接入'" /></dd></template></dl><ManualYiyiStatus :permissions="session.permissions" /></section>
    </main></div>
  </div>
</template>

<style scoped>
.topbar{gap:24px}
.top-navigation{display:block;min-height:0;flex:1}
.top-navigation>.main-content{height:100%;padding:16px}
@media(max-width:900px){.identity{display:none}}
@media(max-width:700px){.topbar{height:auto;flex-wrap:wrap;gap:0;padding:10px 16px 0}.brand{width:100%;margin-bottom:4px}.top-navigation-control{flex-basis:100%}.top-navigation>.main-content{padding:10px}}
@media(min-width:701px) and (max-height:650px){.top-navigation>.main-content{padding:8px}}
</style>
