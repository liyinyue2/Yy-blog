<script setup>
/**
 * 工作台 —— 数字空间首页
 * 组件：网站状态 / 今日待办 / 番茄钟 / 内容动态 / 快捷启动 / 最近访问
 */
import { ref, computed, onMounted, inject } from 'vue'
import { useRouter } from 'vue-router'
import { api, asList, errOf } from '../api/client'
import { projectStatusLabel } from '../constants'
import PomodoroCard from '../components/PomodoroCard.vue'
import { priorityOf } from './priority'

const router = useRouter()

const stats = ref(null)
const todos = ref([])
const recentArticles = ref([])
const recentMessages = ref([])
const recentProjects = ref([])
const pomodoros = ref([])
const failed = ref([])
const loading = ref(true)

/* ---------- 待处理提醒 ---------- */
const allProjects = ref([])
const alerts = ref([])
const alertCounts = ref({ high: 0, medium: 0, info: 0 })
const alertErr = ref('')
const dismissingAlert = ref(null)
const refreshAlertBadge = inject('refreshAlertBadge', () => {})
const LEVELS = { high: '高', medium: '中', info: '提示' }

const applyAlerts = r => {
  if (!r.ok) {
    alerts.value = []
    alertCounts.value = { high: 0, medium: 0, info: 0 }
    return
  }
  alerts.value = asList(r.data.items)
  const c = r.data.open_counts || {}
  alertCounts.value = {
    high: Number(c.high) || 0,
    medium: Number(c.medium) || 0,
    info: Number(c.info) || 0,
  }
}
const loadAlerts = async () => {
  const r = await api('/api/space/plans/alerts?status=open&limit=50')
  if (!r.ok) { alertErr.value = errOf(r.data, '提醒刷新失败'); return }
  alertErr.value = ''
  applyAlerts(r)
}
const dismissAlert = async a => {
  if (dismissingAlert.value !== null) return
  dismissingAlert.value = a.id
  const r = await api(`/api/space/plans/alerts/${a.id}/dismiss`, { method: 'POST' })
  dismissingAlert.value = null
  if (!r.ok) { alertErr.value = errOf(r.data, '忽略失败'); return }
  await loadAlerts()          // 只刷新提醒卡片，不重拉站点统计等待办
  refreshAlertBadge()
}

const alertTotal = computed(() => alertCounts.value.high + alertCounts.value.medium + alertCounts.value.info)
/* 接口按等级排序，这里按 id 取真正最近的三条 */
const recentAlerts = computed(() => [...alerts.value].sort((a, b) => (b.id || 0) - (a.id || 0)).slice(0, 3))
const projectName = id => allProjects.value.find(p => String(p.id) === String(id))?.name || `项目 #${id}`
const levelLabel = lv => LEVELS[lv] || '提示'
const fmtTime = v => String(v || '').slice(5, 16)

const load = async () => {
  const [s, td, arts, msgs, projs, po, al] = await Promise.all([
    api('/api/stats'),
    api('/api/workspace/todos?limit=8'),
    api('/api/admin/articles'),
    api('/api/admin/messages'),
    api('/api/admin/projects'),
    api('/api/space/pomodoro?limit=20'),
    api('/api/space/plans/alerts?status=open&limit=50'),
  ])
  const bad = []
  if (!s.ok) bad.push('站点统计')
  if (!td.ok) bad.push('待办')
  if (!po.ok) bad.push('番茄钟')
  if (!al.ok) bad.push('提醒')
  failed.value = bad
  stats.value = s.ok ? s.data : null
  todos.value = td.ok ? asList(td.data) : []
  recentArticles.value = arts.ok ? asList(arts.data).slice(0, 4) : []
  recentMessages.value = msgs.ok ? asList(msgs.data).slice(0, 4) : []
  allProjects.value = projs.ok ? asList(projs.data) : []
  recentProjects.value = allProjects.value.slice(0, 3)
  pomodoros.value = po.ok ? asList(po.data) : []
  applyAlerts(al)
  loading.value = false
}

const toggleTodo = async t => {
  await api('/api/workspace/todos/' + t.id, { method: 'PUT', body: JSON.stringify({ ...t, done: !t.done }) })
  load()
}

/* ---------- 番茄钟（组件复用，独立页在「效率工具」） ---------- */
const todayFocus = computed(() => {
  const d = new Date().toISOString().slice(0, 10)
  return pomodoros.value.filter(p => String(p.started_at || '').slice(0, 10) === d)
    .reduce((n, p) => n + (p.minutes || 0), 0)
})
const onPomo = () => load()

/* ---------- 快捷启动 / 最近访问 ---------- */
const QUICK = [
  { label: '写文章', to: '/space/site/write' },
  { label: '留言审核', to: '/space/site/messages' },
  { label: '知识库', to: '/space/notes' },
  { label: '云文件', to: '/space/files' },
  { label: '待办', to: '/space/todos' },
  { label: '站点设置', to: '/space/site/settings' },
]
const recent = ref(JSON.parse(localStorage.getItem('space-recent') || '[]'))
const go = to => router.push(to)

const onVisible = () => { if (!document.hidden) recent.value = JSON.parse(localStorage.getItem('space-recent') || '[]') }
onMounted(() => { load(); document.addEventListener('visibilitychange', onVisible) })
</script>

<template>
  <section class="dash">
    <p v-if="failed.length" class="dash-warn">数据未取到：{{ failed.join('、') }}（其余组件不受影响）</p>

    <div class="dash-grid">
      <!-- 网站状态 -->
      <div class="card widget">
        <h3>网站状态</h3>
        <div class="kv" v-if="stats">
          <div><b>{{ stats.articles }}</b><span>文章</span></div>
          <div><b>{{ stats.categories }}</b><span>分类</span></div>
          <div><b>{{ stats.messages }}</b><span>留言</span></div>
          <div><b>{{ stats.subscribers }}</b><span>订阅者</span></div>
          <div><b>{{ stats.views }}</b><span>总阅读</span></div>
        </div>
        <p v-else class="hint">正在加载…</p>
      </div>

      <!-- 待处理提醒 -->
      <div class="card widget alerts-widget">
        <div class="al-head">
          <h3>待处理提醒</h3>
          <router-link to="/space/alerts" class="al-more">查看全部</router-link>
        </div>
        <div class="al-summary">
          <span class="al-total">总计 <b>{{ alertTotal }}</b></span>
          <span class="al-stat lv-high">高 <b>{{ alertCounts.high }}</b></span>
          <span class="al-stat lv-medium">中 <b>{{ alertCounts.medium }}</b></span>
          <span class="al-stat lv-info">提示 <b>{{ alertCounts.info }}</b></span>
        </div>
        <ul class="al-list">
          <li v-for="a in recentAlerts" :key="a.id">
            <div class="al-line">
              <span class="al-lv" :class="'lv-' + (LEVELS[a.level] ? a.level : 'info')">{{ levelLabel(a.level) }}</span>
              <span class="al-title" :title="a.title">{{ a.title }}</span>
            </div>
            <div class="al-meta">
              <span>{{ projectName(a.project_id) }}</span>
              <span>{{ fmtTime(a.created_at) }}</span>
              <button type="button" class="al-dismiss" :disabled="dismissingAlert !== null"
                      @click="dismissAlert(a)">{{ dismissingAlert === a.id ? '忽略中…' : '忽略' }}</button>
            </div>
          </li>
          <li v-if="!recentAlerts.length && !loading" class="hint al-empty">暂无风险提醒</li>
        </ul>
        <p v-if="alertErr" class="al-err">{{ alertErr }}</p>
      </div>

      <!-- 番茄钟 -->
      <div class="card widget">
        <h3>番茄钟</h3>
        <PomodoroCard @completed="onPomo" />
        <p class="hint">今日专注 {{ todayFocus }} 分钟</p>
      </div>

      <!-- 今日待办 -->
      <div class="card widget">
        <h3>待办事项</h3>
        <ul class="todo-list">
          <li v-for="t in todos" :key="t.id">
            <button type="button" class="tick" :class="{ on: t.done }" @click="toggleTodo(t)"
                    :aria-label="t.done ? '标记未完成' : '标记完成'">✓</button>
            <span :class="{ done: t.done }">{{ t.content }}</span>
            <em class="g-tag" :class="'p-' + priorityOf(t.priority).tone">{{ priorityOf(t.priority).label }}</em>
            <em v-if="t.due" class="g-tag">{{ t.due }}</em>
          </li>
          <li v-if="!todos.length && !loading" class="hint">暂无待办，去「效率工具 → 待办事项」添加。</li>
        </ul>
      </div>

      <!-- 快捷启动 -->
      <div class="card widget">
        <h3>快捷启动</h3>
        <div class="quick">
          <button v-for="q in QUICK" :key="q.to" type="button" @click="go(q.to)">{{ q.label }}</button>
        </div>
        <h3 class="mt">最近访问</h3>
        <ul class="recent">
          <li v-for="(r, i) in recent.slice(0, 6)" :key="i">
            <button type="button" @click="go(r.to)">{{ r.label }}</button><span>{{ r.at }}</span>
          </li>
          <li v-if="!recent.length" class="hint">还没有访问记录。</li>
        </ul>
      </div>

      <!-- 内容动态 -->
      <div class="card widget span2">
        <h3>内容动态</h3>
        <div class="feed">
          <div>
            <h4>最近更新的文章</h4>
            <ul>
              <li v-for="a in recentArticles" :key="a.slug">{{ a.title }}<span>{{ a.date }}</span></li>
              <li v-if="!recentArticles.length" class="hint">还没有文章。</li>
            </ul>
          </div>
          <div>
            <h4>最近留言</h4>
            <ul>
              <li v-for="m in recentMessages" :key="m.id">{{ m.name }}：{{ (m.content || '').slice(0, 24) }}<span>{{ (m.created_at || '').slice(5, 10) }}</span></li>
              <li v-if="!recentMessages.length" class="hint">还没有留言。</li>
            </ul>
          </div>
          <div>
            <h4>项目</h4>
            <ul>
              <li v-for="p in recentProjects" :key="p.id">{{ p.name }} · {{ p.progress }}%<span>{{ projectStatusLabel(p.status) }}</span></li>
              <li v-if="!recentProjects.length" class="hint">还没有项目。</li>
            </ul>
          </div>
        </div>
      </div>
    </div>
  </section>
</template>

<style scoped>
.al-head { display: flex; align-items: center; justify-content: space-between; gap: 12px; }
.al-head h3 { margin: 0; }
.al-more { font-size: 12px; color: var(--ai-accent, #4778E8); }
.al-more:hover { color: var(--ai-accent, #4778E8); transform: none; }
.al-summary { display: flex; flex-wrap: wrap; gap: 8px; margin: 4px 0 14px; }
.al-summary > span {
  display: inline-flex; align-items: center; gap: 6px; padding: 4px 10px;
  font-size: 11.5px; border: 1px solid var(--ai-border, #E8EAF0);
  border-radius: var(--ai-r-sm, 8px); background: var(--ai-bg, #F7F8FA);
  color: var(--ai-muted, #8A9099);
}
.al-summary b { font-size: 13px; color: var(--ai-text, #20242C); font-variant-numeric: tabular-nums; }
.al-list { list-style: none; display: flex; flex-direction: column; gap: 8px; }
.al-list li {
  padding: 9px 12px; border: 1px solid var(--ai-border, #E8EAF0);
  border-radius: var(--ai-r-md, 12px); background: var(--ai-card, #FFFFFF);
}
.al-line { display: flex; align-items: center; gap: 8px; min-width: 0; }
.al-title { font-size: 13px; color: var(--ai-text, #20242C); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.al-meta { display: flex; align-items: center; gap: 8px; margin-top: 5px; font-size: 11.5px; color: var(--ai-muted, #8A9099); }
.al-meta > span { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.al-dismiss {
  margin-left: auto; flex: none; padding: 2px 9px; font-size: 11.5px;
  border: 1px solid var(--ai-border, #E8EAF0); border-radius: var(--ai-r-sm, 8px);
  background: var(--ai-card, #FFFFFF); color: var(--ai-muted, #8A9099); box-shadow: none;
}
.al-dismiss:hover:not(:disabled) { background: var(--ai-bg, #F7F8FA); color: var(--ai-text, #20242C); transform: none; }
.al-lv {
  display: inline-flex; align-items: center; padding: 2px 8px; flex: none;
  border-radius: var(--ai-r-sm, 8px); font-size: 11px;
  background: color-mix(in srgb, currentColor 10%, transparent);
}
.lv-high { color: var(--ai-danger, #D9534F); }
.lv-medium { color: var(--ai-warn, #D99A35); }
.lv-info { color: var(--ai-muted, #8A9099); }
.al-list li.al-empty { padding: 18px 0; border: 0; background: none; text-align: center; }
.al-err { margin-top: 8px; font-size: 11.5px; color: var(--ai-danger, #D9534F); }
</style>
