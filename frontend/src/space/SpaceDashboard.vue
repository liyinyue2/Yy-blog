<script setup>
/**
 * 工作台 —— 数字空间首页 · v2.0 MagicBento 便当格（Liquid Glass）
 *
 * 单个 MagicBento 4×6 便当格（vendored 自 vue-bits，MIT）取代旧双列 GlassCard 布局：
 * 番茄钟 / 我的状态 / 时钟 / 待处理提醒 / 待办 / 新闻 / 站内入口 / 内容动态 / 快捷启动 / 最近访问，
 * 全部 widget 与数据源保留；每个 widget 的 markup 位于 <template #序号> 插槽（序号 = BENTO_ITEMS 顺序）。
 *
 * 数据全部来自现有接口（stats / todos / alerts / pomodoro / news 代理），
 * "本月完成"按 todos.completed_at 现算，无任何假数据。
 */
import { ref, computed, onMounted, onBeforeUnmount, inject } from 'vue'
import { useRouter } from 'vue-router'
import { api, asList, errOf } from '../api/client'
import { projectStatusLabel } from '../constants'
import PomodoroCard from '../components/PomodoroCard.vue'
import MagicBento from '../components/vue-bits/MagicBento.vue'
import GlassButton from '../components/vue-bits/GlassButton.vue'
import GlassShortcut from '../components/glass/GlassShortcut.vue'
import { priorityOf } from './priority'

const router = useRouter()

const stats = ref(null)
const todos = ref([])
const doneTodos = ref([])
const recentArticles = ref([])
const recentMessages = ref([])
const recentProjects = ref([])
const pomodoros = ref([])
const failed = ref([])
const loading = ref(true)

const allProjects = ref([])
const alerts = ref([])
const alertCounts = ref({ high: 0, medium: 0, info: 0 })
const alertErr = ref('')
const dismissingAlert = ref(null)
const refreshAlertBadge = inject('refreshAlertBadge', () => {})
const LEVELS = { high: '高', medium: '中', info: '提示' }

const applyAlerts = r => {
  if (!r.ok) { alertErr.value = errOf(r.data, '提醒读取失败'); return }
  const d = asList(r.data)
  alerts.value = d
  const c = r.data.open_counts || {}
  alertCounts.value = {
    high: Number(c.high || 0), medium: Number(c.medium || 0), info: Number(c.info || 0),
  }
}

const loadAlerts = async () => {
  const r = await api('/api/space/plans/alerts?status=open&limit=50')
  applyAlerts(r)
}

const dismissAlert = async a => {
  dismissingAlert.value = a.id
  const r = await api(`/api/space/plans/alerts/${a.id}/dismiss`, { method: 'POST' })
  dismissingAlert.value = null
  if (r.ok) { await loadAlerts(); refreshAlertBadge() }
}

const alertTotal = computed(() => alertCounts.value.high + alertCounts.value.medium + alertCounts.value.info)

const recentAlerts = computed(() => [...alerts.value].sort((a, b) => (b.id || 0) - (a.id || 0)).slice(0, 3))
const projectName = id => allProjects.value.find(p => String(p.id) === String(id))?.name || `项目 #${id}`
const levelLabel = lv => LEVELS[lv] || '提示'
const fmtTime = v => String(v || '').slice(5, 16)

const load = async () => {
  const [s, td, done, arts, msgs, projs, po, al] = await Promise.all([
    api('/api/stats'),
    api('/api/workspace/todos?limit=8'),
    api('/api/workspace/todos?limit=200&done=1'),
    api('/api/admin/articles'),
    api('/api/admin/messages'),
    api('/api/admin/projects'),
    api('/api/space/pomodoro?limit=20'),
    api('/api/space/plans/alerts?status=open&limit=50'),
  ])
  const bad = []
  if (s.ok) stats.value = s.data; else bad.push('网站状态')
  if (td.ok) todos.value = asList(td.data); else bad.push('待办')
  if (done.ok) doneTodos.value = asList(done.data)
  if (arts.ok) recentArticles.value = asList(arts.data).slice(0, 5)
  if (msgs.ok) recentMessages.value = asList(msgs.data).slice(0, 5)
  if (projs.ok) {
    recentProjects.value = asList(projs.data).slice(0, 5)
    allProjects.value = asList(projs.data)
  }
  if (po.ok) pomodoros.value = asList(po.data)
  applyAlerts(al)
  if (bad.length) failed.value = bad
  loading.value = false
}

const toggleTodo = async t => {
  await api('/api/workspace/todos/' + t.id, { method: 'PUT', body: JSON.stringify({ ...t, done: !t.done }) })
  load()
}

const todayFocus = computed(() => {
  const d = new Date().toISOString().slice(0, 10)
  return pomodoros.value.filter(p => String(p.started_at || '').slice(0, 10) === d)
    .reduce((n, p) => n + (p.minutes || 0), 0)
})

/* 本月完成：按 todos.completed_at 的月份现算（真实口径，替代参考图里博客没有的"上月收入"） */
const doneThisMonth = computed(() => {
  const prefix = new Date().toISOString().slice(0, 7)
  return doneTodos.value.filter(t => String(t.completed_at || '').slice(0, 7) === prefix).length
})

const onPomo = () => load()

/* ---------- 时钟 ---------- */
const now = ref(new Date())
let clockTimer = null
const hhmm = computed(() => now.value.toLocaleTimeString('zh-CN', { hour: '2-digit', minute: '2-digit', hour12: false }))
const dateLine = computed(() => now.value.toLocaleDateString('zh-CN', { year: 'numeric', month: 'long', day: 'numeric', weekday: 'long' }))
const greeting = computed(() => {
  const h = now.value.getHours()
  if (h < 5) return '夜深了'
  if (h < 11) return '早上好'
  if (h < 14) return '中午好'
  if (h < 18) return '下午好'
  return '晚上好'
})

/* 模拟指针钟：秒针 6°/s，分针带秒级微移，时针带分钟级微移 */
const secAngle = computed(() => now.value.getSeconds() * 6)
const minAngle = computed(() => now.value.getMinutes() * 6 + now.value.getSeconds() * 0.1)
const hrAngle = computed(() => (now.value.getHours() % 12) * 30 + now.value.getMinutes() * 0.5)

/* ---------- 新闻（真实 RSS 代理） ---------- */
const news = ref([])
const newsFailed = ref(false)
const loadNews = async () => {
  const r = await api('/api/space/news')
  if (r.ok && r.data.ok) news.value = r.data.items || []
  else newsFailed.value = true
}
const fmtNewsDate = v => {
  const m = String(v || '').match(/(\d{4})-(\d{2})-(\d{2})/) || String(v || '').match(/(\w{3}), (\d{2}) (\w{3})/)
  if (m && m.length >= 4) return `${m[2]}-${m[3]}`
  return String(v || '').slice(5, 10)
}

/* ---------- 快捷启动（外链图标 + 站内入口） / 最近访问 ---------- */
/* 品牌图标：参考稿的彩色 SVG，走 v-html 注入（内容为硬编码常量，无外部输入） */
const QUICK_SITES = [
  {
    label: 'GitHub',
    to: 'https://github.com',
    icon: '<svg viewBox="0 0 24 24" style="color:#24292e"><path d="M9 19c-4.3 1.4-4.3-2.5-6-3m12 6v-3.9a3.4 3.4 0 0 0-.9-2.7c3-.3 6.1-1.5 6.1-6.7a5.2 5.2 0 0 0-1.4-3.6 4.8 4.8 0 0 0-.1-3.6S17.5 1.2 14 3.5a13.2 13.2 0 0 0-7 0C3.5 1.2 2.3 1.5 2.3 1.5a4.8 4.8 0 0 0-.1 3.6A5.2 5.2 0 0 0 .8 8.7c0 5.2 3.1 6.4 6.1 6.7A3.4 3.4 0 0 0 6 18.1V22"/></svg>',
  },
  {
    label: 'ChatGPT',
    to: 'https://chatgpt.com',
    icon: '<svg viewBox="0 0 24 24" style="color:#10a37f"><path d="M12 3.2a4.6 4.6 0 0 0-4.4 3.3 4.5 4.5 0 0 0-3.1 7.8 4.5 4.5 0 0 0 4.4 6.5 4.5 4.5 0 0 0 7.8-1.1 4.5 4.5 0 0 0 2.4-8.1A4.5 4.5 0 0 0 12 3.2Z"/><path d="m8 6.5 8 4.6v6.4M4.5 14.5l8-4.6 5.5 3.2M8.5 20v-9.2l5.5-3.2"/></svg>',
  },
  {
    label: 'CSDN',
    to: 'https://www.csdn.net',
    icon: '<svg viewBox="0 0 24 24" style="color:#fc5531"><path d="M18.5 5.5A9 9 0 1 0 21 12h-4a5 5 0 1 1-1.4-3.5z"/><path d="M13 10h8v4h-8z"/></svg>',
  },
  {
    label: 'Bilibili',
    to: 'https://www.bilibili.com',
    icon: '<svg viewBox="0 0 24 24" style="color:#fb7299"><rect x="3" y="7" width="18" height="14" rx="3"/><path d="m8 3 3 3m5-3-3 3M9 12v4m6-4v4"/></svg>',
  },
  {
    label: 'Docker',
    to: 'https://hub.docker.com',
    icon: '<svg viewBox="0 0 24 24" style="color:#2496ed"><path d="M2 13h20c-.5 4-3.5 7-8 7H9c-3.5 0-6-2.5-7-7Z"/><path d="M5 9h3v3H5zm4 0h3v3H9zm4 0h3v3h-3zm-4-4h3v3H9zm4 0h3v3h-3zm4 4h3v3h-3z"/></svg>',
  },
  {
    label: 'Google',
    to: 'https://www.google.com',
    icon: '<svg viewBox="0 0 24 24" style="color:#4285f4"><path d="M21 12.2c0-.7-.1-1.4-.2-2H12v3.8h5.1a4.4 4.4 0 0 1-1.9 2.9v2.4h3.1c1.8-1.7 2.7-4.2 2.7-7.1Z"/><path d="M12 21c2.5 0 4.6-.8 6.2-2.2l-3.1-2.4c-.9.6-1.9 1-3.1 1-2.4 0-4.5-1.6-5.2-3.8H3.6v2.5A9.4 9.4 0 0 0 12 21Z"/><path d="M6.8 13.6a5.6 5.6 0 0 1 0-3.2V7.9H3.6a9.3 9.3 0 0 0 0 8.2z"/><path d="M12 6.6c1.4 0 2.7.5 3.7 1.5l2.8-2.8A9.2 9.2 0 0 0 3.6 7.9l3.2 2.5c.7-2.2 2.8-3.8 5.2-3.8Z"/></svg>',
  },
  {
    label: 'YouTube',
    to: 'https://www.youtube.com',
    icon: '<svg viewBox="0 0 24 24" style="color:#ff0000"><path d="M21 7.2a2.5 2.5 0 0 0-1.8-1.8C17.6 5 12 5 12 5s-5.6 0-7.2.4A2.5 2.5 0 0 0 3 7.2 26 26 0 0 0 2.6 12a26 26 0 0 0 .4 4.8 2.5 2.5 0 0 0 1.8 1.8C6.4 19 12 19 12 19s5.6 0 7.2-.4a2.5 2.5 0 0 0 1.8-1.8 26 26 0 0 0 .4-4.8 26 26 0 0 0-.4-4.8Z"/><path d="m10 9 5 3-5 3z"/></svg>',
  },
  {
    label: '翻译',
    to: 'https://translate.google.com',
    icon: '<svg viewBox="0 0 24 24" style="color:#4285f4"><path d="M3 5h12M9 3v2m5 0c-.5 4-3.5 7-7 9m-2-6c1 3 4 6 7 7M14 20l4-10 4 10m-6.5-3h5"/></svg>',
  },
]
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
onMounted(() => {
  load(); loadNews()
  clockTimer = setInterval(() => { now.value = new Date() }, 1000)
  document.addEventListener('visibilitychange', onVisible)
})
onBeforeUnmount(() => {
  clearInterval(clockTimer)
  document.removeEventListener('visibilitychange', onVisible)
})

/* MagicBento 便当格：items 顺序 = 插槽序号（#0-#9），colSpan/rowSpan 为占格。
   4 列 × 6 行恰好排满（grid-auto-flow: row dense 回填空洞）：
   r1-2 番茄钟(2×2) + 我的状态(2×1) + 时钟(2×1)
   r3-4 提醒 / 待办 / 新闻 / 快捷启动（各 1×2，快捷启动由 dense 回填到 r3-4 第 4 列）
   r5-6 站内入口(2×1) + 内容动态(2×2)；r6 最近访问(2×1) */
const BENTO_ITEMS = [
  { id: 'pomo', colSpan: 2, rowSpan: 2 },
  { id: 'stats', colSpan: 2 },
  { id: 'clock', colSpan: 2 },
  { id: 'alerts', rowSpan: 2 },
  { id: 'todos', rowSpan: 2 },
  { id: 'news', rowSpan: 2 },
  { id: 'entry', colSpan: 2 },
  { id: 'feed', colSpan: 2, rowSpan: 2 },
  { id: 'quick', rowSpan: 2 },
  { id: 'recent', colSpan: 2 },
]
</script>

<template>
  <section class="dash">
    <p v-if="failed.length" class="dash-warn">数据未取到：{{ failed.join('、') }}（其余组件不受影响）</p>

        <div class="hello">
          <h2>{{ greeting }}<span class="hello-wave" aria-hidden="true">👋</span></h2>
          <p>在代码与热爱之间，探索更大的世界 · Y's Space</p>
        </div>

    <!-- 2026-12-09 全局折射开关（用户裁决：开=全局开含滚动中、不做滚动隐藏）：
         界面设置开/关写 localStorage.refraction，GlassSurface 全局读取决定折射是否生效；
         本网格恒传 :refraction="true"，实际生效与否由全局开关控制。
         数据与裁决见 docs/UI-液态玻璃按钮标签规范.md。 -->
    <MagicBento
      class="mb-glass"
      :items="BENTO_ITEMS"
      :columns="4"
      :row-height="170"
      :gap="12"
      :radius="20"
      :refraction="true"
      :intro="true"
      :enable-spotlight="true"
      :enable-border-glow="true"
      :enable-stars="false"
      :enable-tilt="false"
      :enable-magnetism="false"
    >
      <template #0>
        <div class="w-pomo">
            <h3><i class="h-ico" style="color:#ef4444"><svg viewBox="0 0 24 24"><path d="M12 8a6 6 0 1 0 0 12 6 6 0 0 0 0-12zM12 5V3M9 2h6M12 11v4h3"/></svg></i>番茄钟</h3>
            <PomodoroCard @completed="onPomo" />
            <p class="hint">今日专注 {{ todayFocus }} 分钟</p>
        </div>
      </template>
      <template #1>
        <div class="w-stats">
            <h3><i class="h-ico" style="color:#6366f1"><svg viewBox="0 0 24 24"><path d="M3 12h4l3-8 4 16 3-8h4"/></svg></i>我的状态</h3>
            <div class="stats-row" v-if="stats">
              <div class="stat">
                <span class="stat-ico gl-stat-ico" style="color:#6366f1"><svg viewBox="0 0 24 24"><path d="M7 3h7l4 4v14H7zM14 3v4h4M10 12h5M10 16h5"/></svg></span>
                <b>{{ stats.articles }}</b><em>文章</em>
              </div>
              <div class="stat">
                <span class="stat-ico gl-stat-ico" style="color:#0ea5e9"><svg viewBox="0 0 24 24"><path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7-10-7-10-7z"/><circle cx="12" cy="12" r="3"/></svg></span>
                <b>{{ stats.views }}</b><em>总阅读</em>
              </div>
              <div class="stat">
                <span class="stat-ico gl-stat-ico" style="color:#10b981"><svg viewBox="0 0 24 24"><path d="M20 11.5a7.5 7.5 0 0 1-7.5 7.5H6l-3 2v-6.5A7.5 7.5 0 1 1 20 11.5z"/></svg></span>
                <b>{{ stats.messages }}</b><em>留言</em>
              </div>
              <div class="stat">
                <span class="stat-ico gl-stat-ico" style="color:#f59e0b"><svg viewBox="0 0 24 24"><path d="M12 12a4 4 0 1 0 0-8 4 4 0 0 0 0 8zM4.5 20a7.5 7.5 0 0 1 15 0"/></svg></span>
                <b>{{ stats.subscribers }}</b><em>订阅者</em>
              </div>
              <div class="stat">
                <span class="stat-ico gl-stat-ico" style="color:#22c55e"><svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="9"/><path d="m8 12 2.5 2.5L16 9"/></svg></span>
                <b>{{ doneThisMonth }}</b><em>本月完成</em>
              </div>
            </div>
            <p v-else class="hint">正在加载…</p>
        </div>
      </template>
      <template #2>
        <div class="clock-card">
            <div class="clock-face">
              <b>{{ hhmm }}</b>
              <span>{{ dateLine }}</span>
              <div class="clock-meta">
                <span>今日专注 <b>{{ todayFocus }}</b> 分钟</span>
                <span v-if="alertTotal">待处理提醒 <b>{{ alertTotal }}</b> 条</span>
              </div>
            </div>
            <div class="analog-clock" aria-hidden="true">
              <span class="hand hour" :style="{ transform: `rotate(${hrAngle}deg)` }"></span>
              <span class="hand minute" :style="{ transform: `rotate(${minAngle}deg)` }"></span>
              <span class="hand second" :style="{ transform: `rotate(${secAngle}deg)` }"></span>
              <i class="clock-pin"></i>
            </div>
        </div>
      </template>
      <template #3>
        <div class="w-alerts">
            <div class="al-head">
              <h3><i class="h-ico" style="color:#f59e0b"><svg viewBox="0 0 24 24"><path d="M12 3a5.5 5.5 0 0 0-5.5 5.5c0 4-1.5 5.5-1.5 5.5h14s-1.5-1.5-1.5-5.5A5.5 5.5 0 0 0 12 3zM10 18a2 2 0 0 0 4 0"/></svg></i>待处理提醒</h3>
              <router-link to="/space/alerts" class="al-more">更多 ›</router-link>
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
                  <button type="button" class="al-dismiss" :disabled="dismissingAlert === a.id"
                          @click="dismissAlert(a)">{{ dismissingAlert === a.id ? '忽略中…' : '忽略' }}</button>
                </div>
              </li>
              <li v-if="!recentAlerts.length && !loading" class="hint al-empty">暂无风险提醒</li>
            </ul>
            <p v-if="alertErr" class="al-err">{{ alertErr }}</p>
        </div>
      </template>
      <template #4>
        <div class="w-todos">
            <div class="al-head">
              <h3><i class="h-ico" style="color:#8b5cf6"><svg viewBox="0 0 24 24"><path d="M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18m-4 9 2.5 2.5L16 9"/></svg></i>待办事项</h3>
              <router-link to="/space/todos" class="al-more">更多 ›</router-link>
            </div>
            <ul class="todo-list">
              <li v-for="t in todos.slice(0, 5)" :key="t.id">
                <button type="button" class="tick" :class="{ on: t.done }"
                        :aria-label="t.done ? '标记未完成' : '标记完成'"
                        @click="toggleTodo(t)">
                  <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M5 12.5 10 17l9-10"/></svg>
                </button>
                <span :class="{ done: t.done }">{{ t.content }}</span>
                <em class="g-tag" :class="'p-' + priorityOf(t.priority).tone">{{ priorityOf(t.priority).label }}</em>
                <em v-if="t.due" class="g-tag">{{ t.due }}</em>
              </li>
              <li v-if="!todos.length && !loading" class="hint">暂无待办，去「工具箱 → 待办事项」添加。</li>
            </ul>
        </div>
      </template>
      <template #5>
        <div class="w-news">
            <div class="al-head">
              <h3><i class="h-ico" style="color:#ef4444"><svg viewBox="0 0 24 24"><path d="M12 22c4.5 0 7-3.2 7-7.2 0-3-1.6-5.5-4.2-8.3-.1 2.5-1.2 3.6-2.2 4.2C12.8 6.2 10 3 8.2 2 8.5 6.5 5 9.5 5 14.8 5 19 7.8 22 12 22Z"/></svg></i>新闻资讯</h3>
              <a href="https://news.qq.com" target="_blank" rel="noopener" class="al-more">更多 ›</a>
            </div>
            <ul class="news-list">
              <li v-for="(n, i) in news.slice(0, 6)" :key="i">
                <span class="news-dot" aria-hidden="true"></span>
                <a :href="n.link" target="_blank" rel="noopener" :title="n.title">{{ n.title }}</a>
                <span class="news-date">{{ fmtNewsDate(n.date) }}</span>
              </li>
              <li v-if="!news.length" class="hint">{{ newsFailed ? '新闻源暂时不可用（不影响其它功能）' : '正在加载…' }}</li>
            </ul>
        </div>
      </template>
      <template #6>
        <div class="w-entry">
            <h3><i class="h-ico" style="color:#6366f1"><svg viewBox="0 0 24 24"><path d="M4 7h16v13H4zM4 7l3-4h10l3 4"/></svg></i>站内入口</h3>
            <div class="quick">
              <GlassButton v-for="q in QUICK" :key="q.to" class="quick-btn" plain
                           :width="104" :height="34" :radius="11" @click="go(q.to)">{{ q.label }}</GlassButton>
            </div>
        </div>
      </template>
      <template #7>
        <div class="w-feed">
            <h3><i class="h-ico" style="color:#0ea5e9"><svg viewBox="0 0 24 24"><path d="M4 6h16M4 12h16M4 18h10"/></svg></i>内容动态</h3>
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
      </template>
      <template #8>
        <div class="w-quick">
            <div class="al-head">
              <h3><i class="h-ico" style="color:#f59e0b"><svg viewBox="0 0 24 24"><path d="m13 2-9 12h7l-1 8 10-13h-7z"/></svg></i>快捷启动</h3>
              <router-link to="/space/bookmarks" class="al-more">自定义</router-link>
            </div>
            <div class="qs-grid">
              <GlassShortcut v-for="q in QUICK_SITES" :key="q.label" plain
                             :label="q.label" :href="q.to" :icon="q.icon" />
            </div>
        </div>
      </template>
      <template #9>
        <div class="w-recent">
            <h3>最近访问</h3>
            <ul class="recent">
              <li v-for="(r, i) in recent.slice(0, 6)" :key="i">
                <GlassButton :width="112" :height="28" :radius="9" plain @click="go(r.to)">{{ r.label }}</GlassButton><span>{{ r.at }}</span>
              </li>
              <li v-if="!recent.length" class="hint">还没有访问记录。</li>
            </ul>
        </div>
      </template>
    </MagicBento>
  </section>
</template>

<style scoped>
/* MagicBento 便当格（2026-12-09）：单网格取代旧双列布局。
   网格与全局样式由 MagicBento 组件提供，并重声明卡片标题样式——MagicBento
   卡片没有 .card 类，旧 ".card h3" 及其暗色覆盖不再命中。
   2026-12-09 用户裁决：宽屏下 1320px 上限会在右侧留空带，改为不限宽铺满内容区 */
.magic-bento { max-width: none; }
.dash h3 { font-size: 13.5px; font-weight: 600; color: #f2f6ff; margin: 0 0 10px; }


/* 欢迎语：参考稿直接压在背景上，没有卡片底板。
   加一层极淡的文字辉光，保证落在城市亮部时仍然可读 */
.hello { padding: 0 4px 6px; margin-bottom: 38px; }
.hello h2 { margin: 0; font-size: 28px; font-weight: 700; letter-spacing: -.03em; color: #0f172a; text-shadow: 0 1px 14px rgba(255, 255, 255, .70); }
.hello-wave { margin-left: 6px; }
.hello p { margin: 9px 0 0; font-size: 12.5px; color: #46586f; letter-spacing: .01em; }

/* 待办行：正文省略号 + 标签不换行（否则长标题会把「普通」压成竖排单字） */
.todo-list li { min-width: 0; gap: 11px; }
.todo-list li > span { flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.todo-list .g-tag { flex: none; white-space: nowrap; }

/* 待办复选框：外观由 GlassSurface 折射承担。
   未勾选 = 透明玻璃方框；勾选 = 填充靛蓝并显白色对勾。
   hover 玻璃高光：提亮 + 投影增强 + 微升起（与玻璃按钮交互语言一致）。 */
.todo-list .tick {
  flex: none;
  width: 19px !important; height: 19px !important;
  border-radius: 6px !important;
  cursor: pointer;
  color: transparent;
  transition: background .25s var(--ease-jelly),
              box-shadow var(--gl-t-fast) var(--gl-ease, ease),
              transform var(--gl-t-fast) var(--gl-ease, ease);
}
.todo-list .tick:hover {
  background: rgba(255, 255, 255, 0.28) !important;
  box-shadow:
    inset 0 1px 0 rgba(255, 255, 255, 0.95),
    inset 0 -1px 0 rgba(255, 255, 255, 0.40),
    0 6px 14px -7px rgba(84, 96, 140, 0.34) !important;
  transform: translateY(-1px);
}
.todo-list .tick:active { transform: scale(var(--gl-press-scale, 0.965)); }
.todo-list .tick svg {
  width: 12px; height: 12px;
  fill: none; stroke: #fff; stroke-width: 3; stroke-linecap: round; stroke-linejoin: round;
  opacity: 0; transition: opacity .2s var(--ease-jelly);
}
.todo-list .tick.on {
  background: linear-gradient(180deg, #8a93f4, #6366f1) !important;
  box-shadow: inset 0 0 0 1px rgba(255, 255, 255, .55), 0 2px 7px rgba(99, 102, 241, .40) !important;
}
.todo-list .tick.on svg { opacity: 1; }

/* 卡片标题图标：参考稿的彩色小图标 */
.h-ico { width: 21px; height: 21px; flex: none; display: inline-flex; }
.h-ico svg { width: 100%; height: 100%; fill: none; stroke: currentColor; stroke-width: 1.9; stroke-linecap: round; stroke-linejoin: round; }

/* 状态卡：参考稿的「图标 + 数值 + 标签」五等分 */
.stats-row { display: flex; justify-content: space-between; gap: 8px; text-align: center; }
.stat { flex: 1; display: flex; flex-direction: column; align-items: center; gap: 6px; min-width: 0; }
.stat-ico { width: 24px; height: 24px; color: #94a3b8; }
.stat-ico svg { width: 100%; height: 100%; fill: none; stroke: currentColor; stroke-width: 1.8; stroke-linecap: round; stroke-linejoin: round; }
.stat b { font-size: 24px; font-weight: 700; letter-spacing: -.02em; color: #16213a; font-variant-numeric: tabular-nums; line-height: 1.1; text-shadow: 0 1px 2px rgba(255, 255, 255, .55); }
.stat em { font-style: normal; font-size: 11px; color: #5c6a80; white-space: nowrap; }

/* 时钟卡：大号数字 + 模拟指针钟。
   不再自带不透明白底——参考稿的时间卡同样是玻璃，只是多一层淡紫光晕 */
.clock-card {
  display: flex; align-items: center; justify-content: space-between; gap: 20px;
  min-height: 186px;
}
.clock-face b { font-size: 70px; font-weight: 700; letter-spacing: -3px; color: #262a63; font-variant-numeric: tabular-nums; line-height: 1; }
.clock-face > span { display: block; margin-top: 12px; font-size: 12.5px; color: #5a5fa8; font-weight: 500; }
.clock-meta { display: flex; flex-wrap: wrap; gap: 8px 14px; margin-top: 13px; }
.clock-meta span { font-size: 11.5px; color: #6a7290; }
.clock-meta b { font-size: 13px; color: #4f46e5; font-variant-numeric: tabular-nums; }

.analog-clock {
  position: relative; flex: none;
  width: 122px; height: 122px; border-radius: 50%;
  border: 1px solid rgba(255, 255, 255, .92);
  background: radial-gradient(circle at 34% 26%, rgba(255, 255, 255, .70), rgba(226, 232, 255, .34) 62%, rgba(198, 208, 248, .22));
  -webkit-backdrop-filter: blur(10px);
  backdrop-filter: blur(10px);
  box-shadow:
    inset 0 3px 8px rgba(255, 255, 255, .95),
    inset 0 -6px 14px rgba(150, 166, 226, .22),
    0 8px 20px -8px rgba(70, 92, 160, .26);
}
/* 刻度：12 条短线，比纯靠指针更像一只真表 */
.analog-clock::before {
  content: "";
  position: absolute; inset: 7px;
  border-radius: 50%;
  background:
    repeating-conic-gradient(from 0deg,
      rgba(72, 88, 150, .30) 0deg 1.4deg, transparent 1.4deg 30deg);
  -webkit-mask: radial-gradient(circle, transparent 41px, #000 41px, #000 47px, transparent 47px);
  mask: radial-gradient(circle, transparent 41px, #000 41px, #000 47px, transparent 47px);
  opacity: .85;
}
.hand { position: absolute; bottom: 50%; left: 50%; transform-origin: bottom center; border-radius: 4px; }
.hand.hour { width: 5px; height: 32px; margin-left: -2.5px; background: #2f3a5c; }
.hand.minute { width: 2.5px; height: 42px; margin-left: -1.25px; background: #5b62b8; }
.hand.second { width: 1.5px; height: 48px; margin-left: -.75px; background: #e0608f; }
.clock-pin { position: absolute; top: 50%; left: 50%; width: 9px; height: 9px; border-radius: 50%; background: #5b62b8; transform: translate(-50%, -50%); box-shadow: 0 0 0 3px rgba(255, 255, 255, .80); }

/* 快捷启动：果冻底座 + 品牌色图标 */
.qs-grid { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 6px 12px; }
.qs-tile { display: flex; flex-direction: column; align-items: center; gap: 4px; padding: 1px 0; text-decoration: none; transition: transform .35s var(--ease-jelly, ease); }
.qs-tile:hover { transform: translateY(-4px); }
/* 图标底座：外观由 GlassSurface 的折射负责，这里只保留尺寸与居中 */
.qs-icon { width: 42px !important; height: 42px !important; border-radius: 14px !important; }
.qs-icon__svg { display: grid; place-items: center; width: 100%; height: 100%; }
.qs-icon__svg :deep(svg) { width: 21px; height: 21px; fill: none; stroke: currentColor; stroke-width: 1.8; stroke-linecap: round; stroke-linejoin: round; }
.qs-tile em { font-style: normal; font-size: 10.5px; color: #46586f; font-weight: 500; max-width: 100%; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }

/* 新闻：红点 + 标题 + 日期，与参考稿同构。
   hover 玻璃高光：整行扫过一层白玻璃底 + 红点呼吸放大。 */
.news-list { list-style: none; display: flex; flex-direction: column; gap: 0; }
.news-list li {
  display: flex; align-items: center; gap: 10px;
  padding: 7px 8px; margin: 0 -6px;
  border-radius: 9px;
  box-shadow: inset 0 -1px 0 rgba(15, 23, 42, .06);
  transition: background var(--gl-t-fast, 160ms) var(--gl-ease, ease),
              box-shadow var(--gl-t-fast, 160ms) var(--gl-ease, ease);
}
.news-list li:last-child { box-shadow: none; }
.news-list li:hover {
  background: var(--gl-tint, rgba(255, 255, 255, 0.52));
  -webkit-backdrop-filter: blur(var(--gl-blur-sm, 14px)) saturate(var(--gl-sat-sm, 1.5));
  backdrop-filter: blur(var(--gl-blur-sm, 14px)) saturate(var(--gl-sat-sm, 1.5));
  box-shadow:
    inset 0 1px 0 var(--gl-hl-top, rgba(255, 255, 255, 0.92)),
    inset 0 -1px 0 var(--gl-hl-bottom, rgba(255, 255, 255, 0.36)),
    inset 0 -1px 0 rgba(15, 23, 42, .06),
    0 3px 10px -6px rgba(84, 96, 140, 0.22);
}
.news-list li:hover:last-child {
  box-shadow:
    inset 0 1px 0 var(--gl-hl-top, rgba(255, 255, 255, 0.92)),
    inset 0 -1px 0 var(--gl-hl-bottom, rgba(255, 255, 255, 0.36)),
    0 3px 10px -6px rgba(84, 96, 140, 0.22);
}
.news-dot {
  width: 5px; height: 5px; flex: none; border-radius: 50%;
  background: #f2726f; box-shadow: 0 0 0 3px rgba(242, 114, 111, .14);
  transition: transform var(--gl-t-fast, 160ms) var(--gl-ease, ease),
              box-shadow var(--gl-t-fast, 160ms) var(--gl-ease, ease);
}
.news-list li:hover .news-dot {
  transform: scale(1.25);
  box-shadow: 0 0 0 4px rgba(242, 114, 111, .18);
}
.news-list a {
  flex: 1; min-width: 0; font-size: 13px; color: #33455f;
  overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
}
.news-list a:hover { color: var(--accent); }
.news-date { font-size: 11px; color: #8b96a8; flex: none; font-variant-numeric: tabular-nums; }

/* 以下为原有提醒卡样式（保留） */
.al-head { display: flex; align-items: center; justify-content: space-between; gap: 12px; }
.al-head h3 { margin: 0; }
.al-more { font-size: 12px; color: var(--accent); }
.al-more:hover { color: var(--accent); transform: none; }
.al-summary { display: flex; flex-wrap: wrap; gap: 8px; margin: 4px 0 14px; }
.al-summary > span {
  display: inline-flex; align-items: center; gap: 6px; padding: 4px 10px;
  font-size: 11.5px; border: 1px solid var(--hairline);
  border-radius: var(--r-s); background: var(--gbtn-bg);
  color: var(--ink-3);
}
.al-summary b { font-size: 13px; color: var(--ink); font-variant-numeric: tabular-nums; }
.al-list { list-style: none; display: flex; flex-direction: column; gap: 8px; }
.al-list li {
  padding: 9px 12px; border: 1px solid var(--hairline);
  border-radius: var(--r-m); background: var(--gbtn-bg-soft);
}
.al-line { display: flex; align-items: center; gap: 8px; min-width: 0; }
.al-title { font-size: 13px; color: var(--ink); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.al-meta { display: flex; align-items: center; gap: 8px; margin-top: 5px; font-size: 11.5px; color: var(--ink-3); }
.al-meta > span { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.al-dismiss {
  margin-left: auto; flex: none;
  width: 56px !important; height: 24px !important;
  font-size: 11.5px; color: var(--ink-3);
  cursor: pointer;
  display: inline-flex; align-items: center; justify-content: center;
  line-height: 1;
  /* 2026-12-08 玻璃感回归：恢复官方 fallback 毛玻璃（blur 3px 由组件 :blur 控制），
     小按钮提合成层，滚动时 GPU 缓存采样 */
  will-change: backdrop-filter;
}
.al-lv {
  display: inline-flex; align-items: center; padding: 2px 8px; flex: none;
  border-radius: var(--r-s); font-size: 11px;
  background: color-mix(in srgb, currentColor 10%, transparent);
}
.lv-high { color: var(--danger); }
.lv-medium { color: var(--warn); }
.lv-info { color: var(--ink-3); }
.al-list li.al-empty { padding: 18px 0; border: 0; background: none; text-align: center; }
.al-err { margin-top: 8px; font-size: 11.5px; color: var(--danger); }


/* ---------- GlassSurface 接入后的补充 ----------
   glass-surface 内部已有 padding:.5rem（8px），会给 tick / 图标底座
   这类小控件挤出多余空隙，这里对小尺寸实例归零。 */
.todo-list .tick :deep(.glass-surface__content),
.al-dismiss :deep(.glass-surface__content),
.qs-icon :deep(.glass-surface__content) {
  padding: 0;
}

/* 液态透明（2026-12-08）：tick / al-dismiss 已切到 refraction=true，
   不再叠加白底与 backdrop-filter——折射本身负责质感，白底会盖住折射。
   仅保留 hover/选中态的高光阴影（见 tick 规则）。 */

/* 站内入口 / 最近访问按钮：横向排布，超出换行 */
.quick { display: flex; flex-wrap: wrap; gap: 8px; }
.quick-btn { flex: none; }
.recent li { display: flex; align-items: center; gap: 10px; }
.recent li > span { font-size: 11px; color: var(--ink-3); }

/* ---------- MagicBento 网格适配（2026-12-09） ----------
   便当格 1×1/2×1 可用高度仅 136px（rowHeight 170 − 2×pad 17），
   1×2/2×2 约 318px；以下按格高压紧凑度，数值对齐 space-light.css §5/§7 的暗色配方。 */

/* 状态卡 2×1：标题/图标/数字各收一档（总高 ≈133px ≤ 136px） */
.w-stats h3 { margin-bottom: 6px; }
.stat { gap: 5px; }
.stat-ico { width: 22px; height: 22px; }
.stat b { font-size: 22px; }

/* 时钟卡 2×1：去掉旧 min-height:186px，填满单元格并垂直居中；数字 70→40px */
.clock-card { flex: 1; min-height: 0; }
.clock-face b { font-size: 40px; letter-spacing: -1.5px; }
.clock-face > span { margin-top: 6px; }
.clock-meta { margin-top: 8px; }

/* 快捷启动 1×2：auto-fit 让窄格自动折列（最窄 116px 时 2 列 × 4 行 ≈305px ≤ 318px） */
.qs-grid { grid-template-columns: repeat(auto-fit, minmax(46px, 1fr)); }

/* 提醒卡 1×2：汇总胶囊与列表间距收紧（3 条提醒 ≈277px ≤ 318px） */
.al-summary { gap: 6px; margin: 2px 0 8px; }
.al-list { gap: 6px; }
.al-list li { padding: 7px 10px; }

/* 内容动态 2×2：窄格 auto-fit 折成单列后内容会超高，列表区改为填充 + 内滚动兜底 */
.w-feed { flex: 1; min-height: 0; display: flex; flex-direction: column; }
.feed { flex: 1; min-height: 0; overflow-y: auto; gap: 10px; }
.feed h4 { margin-bottom: 4px; }
.feed ul { gap: 5px; }
.feed li { font-size: 12px; }

/* 最近访问 2×1：旧单列清单改双列网格；窄格省略号防溢出 */
.recent { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 6px 12px; list-style: none; }
.recent li { min-width: 0; }
.recent li > span { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }

/* 忽略 pill：2026-12-09 回退 CSS 液态玻璃——GlassSurface 小宿主 backdrop 滤镜在 pill 内画错位暗斑（读作歪） */
.al-dismiss {
  flex: none;
  width: 56px; height: 24px;
  border-radius: 8px;
  border: 1px solid rgba(255, 255, 255, 0.16);
  background: linear-gradient(180deg, rgba(255, 255, 255, 0.14), rgba(255, 255, 255, 0.05));
  box-shadow:
    inset 0 1px 1px rgba(255, 255, 255, 0.18),
    inset 0 -1px 1px rgba(0, 0, 0, 0.16);
  -webkit-backdrop-filter: blur(6px) saturate(1.4);
  backdrop-filter: blur(6px) saturate(1.4);
  color: rgba(226, 236, 250, 0.82);
  font-size: 11px;
  cursor: pointer;
  transition: background 0.25s ease, border-color 0.25s ease;
}
.al-dismiss:hover:not(:disabled) { background: linear-gradient(180deg, rgba(255, 255, 255, 0.24), rgba(255, 255, 255, 0.10)); border-color: rgba(255, 255, 255, 0.30); }
.al-dismiss:disabled { opacity: 0.6; cursor: default; }
</style>
