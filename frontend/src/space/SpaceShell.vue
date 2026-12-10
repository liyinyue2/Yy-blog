<script setup>
/**
 * SpaceShell —— 个人数字空间外壳 · v1.0 Liquid Glass
 *
 * 结构对齐参考图：
 *   悬浮玻璃侧边栏（头像 + 菜单 + 天气 + 在线状态）
 *   顶栏（搜索 / 时钟 / 通知 / 主题 / 全屏）
 *   底部悬浮 Dock（快捷入口；AI 中心内隐藏，避免遮挡输入区）
 *
 * 导航关系：4 个一级入口（首页 / 网站管理 / AI 中心 / 工具箱）+ 底部 2 个工具位，
 * 站点的全部管理面板统一收在「网站管理」下，子项平铺为顶栏下方的二级页签条。
 */
import { ref, computed, provide, onMounted, onBeforeUnmount, watch, nextTick, defineAsyncComponent, h } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { api, login, logout, isAuthed } from '../api/client'
import ConfirmDialog from '../components/ui/ConfirmDialog.vue'
/* 玻璃导航项：Vue Bits GlassSurface 封装（规范第六节统一组件） */
import GlassNavigationItem from '../components/glass/GlassNavigationItem.vue'
import GlassIconButton from '../components/glass/GlassIconButton.vue'
/* Vue Bits Dock（MIT）：macOS 风格放大镜 Dock，源码级集成 */
import Dock from '../components/vue-bits/Dock.vue'
/* 像素雪背景：只在登录后的空间加载。
   源码：Vue Bits PixelSnow（MIT，零依赖 WebGL2）。
   白色雪花在浅灰页上几乎不可见，故走 lightMode + 浅蓝灰 tint，
   让雪花作为彩色像素可辨。 */
const PixelSnowBg = defineAsyncComponent(() => import('../components/vue-bits/PixelSnowBg.vue'))
import SoapBubbleSearch from '../components/soap-bubble/vue/SoapBubbleSearch.vue'
import SoapBubbleMenu from '../components/soap-bubble/vue/SoapBubbleMenu.vue'

const route = useRoute()
const router = useRouter()

/* 背景调色：现由 PixelSnowBg（像素雪）承担，参数见该组件文件头。
   旧的 ASCII 调色已不再使用（保留常量供降级测试引用）。 */
const ASCII_COLORS = ['#0b1e4e', '#1e3fd8', '#38bdf8', '#a5d8ff']

/* ============================================================
   液态玻璃位移图 + 三档折射 filter
   ------------------------------------------------------------
   按圆角矩形 SDF 自建的位移图（192×192 PNG，14KB 内联）：
   R 通道编码 X 位移、B 通道编码 Y 位移，128 为无位移。
   原库那张图是径向渐变，四角偏移极大（实测角落 R=200/B=213），
   只适合接近正方形的胶囊按钮；拉伸到 738×153 的卡片上会把位移铺满整个元素，
   把背景的竖向楼体错开成可见条纹。自建图中部严格中性、只在边缘 22px 内位移，
   因此同一张图在任意宽高比的元素上都成立。

   关键决策：**只定义一份 SVG filter，全站元素通过 url(#id) 共用**，
   而不是每个卡片/按钮各包一个 <LiquidGlass> 组件。
   后者每个实例都会生成自己的 filter + 内联 base64 位移图（约 8.8KB），
   后台这类元素上百个，DOM 会直接膨胀到 MB 级。

   三档而非一档：feDisplacementMap 的 scale 是**绝对像素**，
   46px 放在 40px 高的按钮上会把整个按钮揉变形，放在 600px 卡片上才只影响边缘。
   所以按元素尺度分 sm / md / lg 三档，各自引用同一张位移图。
   ============================================================ */
const LG_MAP = 'data:image/png;base64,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'

const LG_FILTERS = [
  { id: 'lg-edge-sm', scale: 12 },   /* 按钮 / 标签 / 图标按钮 */
  { id: 'lg-edge-md', scale: 20 },   /* 输入框 / 页签 / Dock */
  { id: 'lg-edge-lg', scale: 28 },   /* 卡片 / 侧栏 / 面板 */
]

const ICONS = {
  home: 'M3 10.5 12 3l9 7.5M5.5 9.5V21h13V9.5M9.5 21v-6h5v6',
  site: 'M3.2 5.5h17.6v13H3.2zM3.2 9.4h17.6M6.4 12.9h5.2M6.4 16h7.6',
  music: 'M9 18.5V6l10-2.5V16M9 18.5a2.5 2.5 0 1 1-5 0 2.5 2.5 0 0 1 5 0zM19 16a2.5 2.5 0 1 1-5 0 2.5 2.5 0 0 1 5 0z',
  chat: 'M4 5h16v11H8.5L4 20zM8 9h8M8 12.5h5',
  ai: 'M12 3l1.9 5.1L19 10l-5.1 1.9L12 17l-1.9-5.1L5 10l5.1-1.9zM18.5 15l.8 2.2 2.2.8-2.2.8-.8 2.2-.8-2.2-2.2-.8 2.2-.8z',
  tools: 'M14.7 6.3a4 4 0 0 1 5 5L21 12l-9 9-2-2 1-1.5-4-4 1.5-1L6 9l2-2zM4 20l3-3',
  user: 'M12 12a4 4 0 1 0 0-8 4 4 0 0 0 0 8zM4.5 20a7.5 7.5 0 0 1 15 0',
  system: 'M12 15a3 3 0 1 0 0-6 3 3 0 0 0 0 6zM19.4 15a1.6 1.6 0 0 0 .3 1.8l.1.1a2 2 0 1 1-2.8 2.8l-.1-.1a1.6 1.6 0 0 0-2.7 1.1V21a2 2 0 1 1-4 0v-.1A1.6 1.6 0 0 0 7.5 19l-.1.1a2 2 0 1 1-2.8-2.8l.1-.1A1.6 1.6 0 0 0 3 13.5H3a2 2 0 1 1 0-4h.1A1.6 1.6 0 0 0 4.6 7l-.1-.1a2 2 0 1 1 2.8-2.8l.1.1a1.6 1.6 0 0 0 2.7-1.1V3a2 2 0 1 1 4 0v.1A1.6 1.6 0 0 0 16.5 5l.1-.1a2 2 0 1 1 2.8 2.8l-.1.1a1.6 1.6 0 0 0 1.1 2.7H21a2 2 0 1 1 0 4h-.1a1.6 1.6 0 0 0-1.5 1.5z',
  bell: 'M12 3a5.5 5.5 0 0 0-5.5 5.5c0 4-1.5 5.5-1.5 5.5h14s-1.5-1.5-1.5-5.5A5.5 5.5 0 0 0 12 3zM10 18a2 2 0 0 0 4 0',
  moon: 'M20 13.5A8 8 0 0 1 10.5 4 8 8 0 1 0 20 13.5z',
  sun: 'M12 8a4 4 0 1 0 0 8 4 4 0 0 0 0-8zM12 3v2M12 19v2M3 12h2M19 12h2M5.6 5.6l1.4 1.4M17 17l1.4 1.4M18.4 5.6 17 7M7 17l-1.4 1.4',
  full: 'M4 9V4h5M20 9V4h-5M4 15v5h5M20 15v5h-5',
  shrink: 'M9 4v5H4M15 4v5h5M9 20v-5H4M15 20v-5h5',
  menu: 'M4 6h16M4 12h16M4 18h16',
  check: 'M5 12.5 10 17l9-10',
  weather: 'M7 18a4.5 4.5 0 1 1 .8-8.9A6 6 0 0 1 19 11a3.5 3.5 0 0 1-1 7z',
  out: 'M9 4h7a1 1 0 0 1 1 1v14a1 1 0 0 1-1 1H9M14 12H3m3-3-3 3 3 3',
}

/* 一级导航：参考稿的扁平结构 —— 不带折叠，4 个主入口 + 底部 2 个工具位。
   子项迁到顶栏下方的二级页签条，功能入口一个不丢。 */
const SECTIONS = [
  {
    key: 'home', label: '首页', base: '/space/dashboard',
    /* 单页分区：不再有二级页签（原「提醒」已移入工具箱） */
    items: [],
  },
  {
    /* 网站管理：站点的全部管理面板都收在这一项下（原「博客」「音乐」「留言」
       三个一级入口本就是同一套 SiteManager 面板，拆开只会让入口重复）。
       标签取短名，为了让 15 项在 1080 宽下一行排完、不必横滚找入口。 */
    key: 'site', label: '网站管理', base: '/space/site/workspace',
    items: [
      { label: '概览', to: '/space/site/workspace' },
      { label: '文章', to: '/space/site/articles' },
      { label: '分类', to: '/space/site/categories' },
      { label: '标签', to: '/space/site/tags' },
      { label: '页面', to: '/space/site/pages' },
      { label: '友链', to: '/space/site/links' },
      { label: '留言', to: '/space/site/messages' },
      { label: '订阅者', to: '/space/site/subscribers' },
      { label: '音乐', to: '/space/site/music' },
      { label: '歌单', to: '/space/site/playlists' },
      { label: '项目', to: '/space/site/projects' },
      { label: '云盘', to: '/space/site/cloud' },
      { label: '媒体资源', to: '/space/site/media' },
      { label: '站点设置', to: '/space/site/settings' },
      { label: '审计日志', to: '/space/site/audit' },
      { label: '账号', to: '/space/site/admins' },
    ],
  },
  {
    key: 'ai', label: 'AI 中心', base: '/space/ai/chat',
    items: [
      { label: 'AI 对话', to: '/space/ai/chat' },
      { label: '模型配置', to: '/space/ai/config' },
      { label: '智能体', to: '/space/ai/agents' },
      { label: '工作流', to: '/space/ai/flows' },
    ],
  },
  {
    key: 'tools', label: '工具箱', base: '/space/todos',
    items: [
      { label: '待办事项', to: '/space/todos' },
      { label: '提醒', to: '/space/alerts', badge: 'alerts' },
      { label: '番茄钟', to: '/space/pomodoro' },
      { label: '知识库', to: '/space/notes' },
      { label: '云文件', to: '/space/files' },
      { label: '书签', to: '/space/bookmarks' },
      { label: 'Bubble UI', to: '/space/bubble' },
      { label: '日程', to: '/space/calendar' },
    ],
  },
]
/* 底部工具位：关于 / 设置 */
const FOOT = [
  {
    key: 'user', label: '关于', base: '/space/profile',
    items: [
      { label: '个人资料', to: '/space/profile' },
      { label: '项目中心', to: '/space/projects-manage' },
      { label: '学习记录', to: '/space/learning' },
      { label: '界面设置', to: '/space/appearance' },
    ],
  },
  {
    key: 'system', label: '设置', base: '/space/system',
    items: [
      { label: '系统状态', to: '/space/system' },
    ],
  },
]
const ALL_SECTIONS = [...SECTIONS, ...FOOT]

const sectionOf = path => {
  if (path.startsWith('/space/dashboard')) return 'home'
  if (path.startsWith('/space/site')) return 'site'
  if (path.startsWith('/space/ai')) return 'ai'
  if (path.startsWith('/space/todos') || path.startsWith('/space/alerts')
      || path.startsWith('/space/pomodoro')
      || path.startsWith('/space/notes') || path.startsWith('/space/files')
      || path.startsWith('/space/bookmarks') || path.startsWith('/space/calendar')) return 'tools'
  if (path.startsWith('/space/profile') || path.startsWith('/space/projects-manage')
      || path.startsWith('/space/learning') || path.startsWith('/space/appearance')) return 'user'
  if (path.startsWith('/space/system')) return 'system'
  return 'home'
}

const authed = ref(isAuthed())
const username = ref('admin')
const password = ref('')
const gateErr = ref('')
const gating = ref(false)
const active = ref(sectionOf(route.path))
/* 当前一级分区：决定二级页签条显示哪一组子项 */
const curSection = computed(() => ALL_SECTIONS.find(s => s.key === active.value) || ALL_SECTIONS[0])

/* 提醒角标：登录/进入空间时拉取一次，不轮询；子页面处理完提醒后主动回调刷新 */
const alertBadge = ref(0)
const loadAlertBadge = async () => {
  const r = await api('/api/space/plans/alerts?status=open&limit=1')
  if (!r.ok || !r.data || !r.data.open_counts) return
  const c = r.data.open_counts
  alertBadge.value = Number(c.high || 0) + Number(c.medium || 0) + Number(c.info || 0)
}
provide('refreshAlertBadge', loadAlertBadge)

const isAi = computed(() => route.path.startsWith('/space/ai'))
/* 「写文章」是文章面板的展开态，路径不同但语义同一个页签，否则进去后页签全部灭掉 */
const tabTarget = computed(() => route.path.startsWith('/space/site/write') ? '/space/site/articles' : route.path)
const isOn = to => {
  const url = new URL(to, 'http://x')
  return url.pathname === tabTarget.value && url.searchParams.toString() === new URLSearchParams(route.query).toString()
}
const go = to => { if (to !== route.path + route.search) router.push(to) }
const pickSection = s => {
  active.value = s.key
  sbOpen.value = false
  go(s.base)
}
/* 二级页签条在窄屏是可横滚的：直接跳到靠右的面板时，把高亮项滚进可视区，
   否则用户看不到自己停在哪一项。容器不需要滚动时 scrollTo 会被钳到 0，无副作用。 */
const subnavRef = ref(null)
const tabEdge = ref({ l: false, r: false })
/* 只有「右侧确实还有内容」才渐隐，否则最后一个页签会被糊掉 */
const syncTabEdge = () => {
  const b = subnavRef.value
  if (!b) return
  tabEdge.value = {
    l: b.scrollLeft > 2,
    r: b.scrollLeft + b.clientWidth < b.scrollWidth - 2,
  }
}
const revealActiveTab = async () => {
  await nextTick()
  const box = subnavRef.value
  const el = box?.querySelector('.subnav-item.on')
  syncTabEdge()
  if (!box || !el) return
  box.scrollTo({ left: el.offsetLeft - (box.clientWidth - el.offsetWidth) / 2, behavior: 'smooth' })
  setTimeout(syncTabEdge, 420)                              // 平滑滚动结束后再同步一次边缘状态
}
watch(() => route.path, p => { active.value = sectionOf(p); revealActiveTab() })

const doLogin = async () => {
  gating.value = true; gateErr.value = ''
  const r = await login(username.value.trim(), password.value)
  if (r.ok) { authed.value = true; startClock(); loadAlertBadge(); loadWeather() }
  else gateErr.value = r.error || '登录失败'
  gating.value = false
}
const doLogout = () => { logout(); authed.value = false; alertBadge.value = 0 }
const onUnauthorized = () => { authed.value = false }

/* 顶栏时钟 */
const now = ref(new Date())
let timer = null
const startClock = () => { clearInterval(timer); timer = setInterval(() => { now.value = new Date() }, 1000) }
const clock = computed(() => now.value.toLocaleTimeString('zh-CN', { hour12: false }))
const today = computed(() => now.value.toLocaleDateString('zh-CN', { month: 'long', day: 'numeric', weekday: 'long' }))

/* 天气（侧边栏底部）：wttr.in 代理，失败显示 — */
const weather = ref(null)
const loadWeather = async () => {
  const r = await api('/api/space/weather')
  weather.value = r.ok ? r.data : { ok: false }
}

/* 主题：后台按需求锁定浅色液态果冻。
   不读写 localStorage.theme，也不改 html[data-theme]；
   视觉层由 styles/space-jelly.css 在 .space-shell 上重定义 token 实现隔离。
   全局深色偏好仍由 /space/appearance 管理，只作用于公开页。 */

/* 全屏 */
const fullscreen = ref(false)
const toggleFullscreen = () => {
  if (document.fullscreenElement) document.exitFullscreen().catch(() => {})
  else document.documentElement.requestFullscreen().catch(() => {})
}
const onFsChange = () => { fullscreen.value = !!document.fullscreenElement }

/* 移动端侧边栏抽屉 */
const sbOpen = ref(false)

/* 底部 Dock：快捷入口（AI 中心内隐藏，避免遮挡输入区）
   2026-12-08 换成 Vue Bits Dock（macOS 放大镜 + 右键菜单）。
   icon 走 renderNode 的 VNode 通道：每个条目一个渲染函数，返回线性描边 SVG。
   分隔符（原 AI 键前的竖线）按官方 dock-separator 形式保留。 */
const dockGlyph = d => () => h(
  'svg',
  { viewBox: '0 0 24 24', width: '22', height: '22', fill: 'none', stroke: 'currentColor',
    'stroke-width': '1.7', 'stroke-linecap': 'round', 'stroke-linejoin': 'round', 'aria-hidden': 'true' },
  [h('path', { d: ICONS[d.icon] })]
)
const DOCK = [
  { label: '工作台', to: '/space/dashboard', icon: 'home' },
  { label: '待办', to: '/space/todos', icon: 'check' },
  { separator: true },
  { label: 'AI', to: '/space/ai/chat', icon: 'ai' },
  { label: '音乐', to: '/space/site/music', icon: 'music' },
  { label: '设置', to: '/space/system', icon: 'system' },
]
const dockOn = d => {
  if (d.to === '/space/ai/chat') return isAi.value
  return route.path === d.to || route.path.startsWith(d.to + '/')
}
/* Dock 组件的 items：图标是 VNode 工厂，点击导航，激活项显示下方圆点 */
const dockItems = computed(() => DOCK.map(d => d.separator
  ? { separator: true }
  : {
      icon: dockGlyph(d),
      label: d.label,
      onClick: () => go(d.to),
      active: dockOn(d),
    }))

/* 聚合搜索 */
const query = ref('')
const searchWrap = ref(null)
const groups = ref([])
const searching = ref(false)
const searchOpen = ref(false)

/* 系统「减少动态效果」偏好：传给背景组件，静止为静态渐变 */
const reducedMotion = ref(
  typeof window !== 'undefined' &&
  window.matchMedia &&
  window.matchMedia('(prefers-reduced-motion: reduce)').matches
)
let motionMq = null
const onMotionChange = (e) => { reducedMotion.value = e.matches }
let searchTimer = null
const onQuery = () => {
  clearTimeout(searchTimer)
  searchTimer = setTimeout(async () => {
    const q = query.value.trim()
    if (!q) { groups.value = []; searchOpen.value = false; return }
    searching.value = true
    const r = await api('/api/space/search?q=' + encodeURIComponent(q))
    groups.value = r.ok ? (r.data.groups || []) : []
    searching.value = false
    searchOpen.value = true
  }, 260)
}
/* Ctrl/⌘ + K 聚焦搜索框（占位文案已标注该快捷键，必须真实可用） */
const onHotkey = e => {
  if (!(e.ctrlKey || e.metaKey) || e.altKey) return
  if (String(e.key).toLowerCase() !== 'k') return
  if (!authed.value) return
  e.preventDefault()
  const input = searchWrap.value?.querySelector('input')
  input?.focus()
  input?.select()
}

/* 搜索接口给的是 v2 静态地址，映射到 SPA 路由 */
const openHit = hit => {  searchOpen.value = false
  if (!hit.url) return
  const post = hit.url.match(/^\/post-(.+)\.html$/)
  if (post) return go('/post/' + post[1])
  if (hit.url.startsWith('/projects')) return // 公开项目页已下线，跳到 404 不如停在这里
  go(hit.url)
}

onMounted(() => {
  if (authed.value) { startClock(); loadAlertBadge(); loadWeather(); revealActiveTab() }
  document.addEventListener('fullscreenchange', onFsChange)
  document.addEventListener('keydown', onHotkey)
  window.addEventListener('resize', syncTabEdge)
  motionMq = window.matchMedia ? window.matchMedia('(prefers-reduced-motion: reduce)') : null
  motionMq?.addEventListener?.('change', onMotionChange)
})
onBeforeUnmount(() => {
  clearInterval(timer); clearTimeout(searchTimer)
  document.removeEventListener('fullscreenchange', onFsChange)
  document.removeEventListener('keydown', onHotkey)
  window.removeEventListener('resize', syncTabEdge)
  motionMq?.removeEventListener?.('change', onMotionChange)
})
</script>

<template>
  <!-- 液态玻璃 filter 定义：隐藏的 0 尺寸 SVG，只提供 <defs> 供 CSS 用 url(#id) 引用 -->
  <svg class="lg-defs" aria-hidden="true" focusable="false" width="0" height="0">
    <defs>
      <filter v-for="f in LG_FILTERS" :id="f.id" :key="f.id"
              x="-30%" y="-30%" width="160%" height="160%"
              color-interpolation-filters="sRGB">
        <!-- preserveAspectRatio 必须是 none：位移图是正方形，用 slice 会按元素
             比例裁成中间一条带，宽卡片的左右两边就拿不到折射数据（只有上下有）。
             拉伸填满才能让四条边都产生边缘位移。 -->
        <feImage x="0" y="0" width="100%" height="100%" result="MAP"
                 preserveAspectRatio="none" :href="LG_MAP" />
        <feDisplacementMap in="SourceGraphic" in2="MAP" :scale="f.scale"
                           xChannelSelector="R" yChannelSelector="B" />
      </filter>
    </defs>
  </svg>

  <!-- 登录门 -->
  <form v-if="!authed" class="space-gate bubble-skin" @submit.prevent="doLogin">
    <h1>个人数字空间</h1>
    <p class="gate-sub">管理网站，也处理学习、项目与日常事务。</p>
    <input v-model="username" type="text" placeholder="用户名" autocomplete="username" />
    <input v-model="password" type="password" placeholder="密码" autocomplete="current-password" />
    <!-- 登录门按钮：space-jelly.css / admin.css 直接 styled 原生 button，例外保留不迁 -->
    <button type="submit" :disabled="gating">{{ gating ? '登录中…' : '进入空间' }}</button>
    <p class="gate-error">{{ gateErr }}</p>
  </form>

  <div v-else class="space-shell bubble-skin" :class="{ 'ai-scope': isAi }">
    <!-- 全屏背景：PixelSnow 像素雪（Vue Bits，MIT）。
         lightMode + 浅蓝灰 tint，让白色系雪花在浅灰页上可辨；
         原 HoloMosaicBg / LiquidGlassBg 保留在仓库，随时可换回。 -->
    <PixelSnowBg :reduced="reducedMotion" />

    <!-- 玻璃折射光场（2026-12-08）：GlassSurface 的 SVG 折射采样"元素背后
         的真实渲染内容"，纯黑雪夜下折射与霜面几乎不可见（vue-bits 演示的
         玻璃感来自玻璃背后的丰富画面）。这里铺一层静态靛蓝/青/紫极光光带，
         作为全站玻璃件的折射与透色来源；fixed + z-index:-1，零组件级开销。 -->
    <div class="space-aurora" aria-hidden="true"></div>

    <!-- 悬浮玻璃侧边栏 -->
    <aside class="space-sidebar" :class="{ open: sbOpen }">
      <div class="sb-brand">
        <div class="sb-avatar" aria-hidden="true">Y</div>
        <div class="sb-brand-text">
          <b>Y's Space</b>
          <span>个人数字空间</span>
        </div>
      </div>

      <nav class="sb-menu" aria-label="空间导航">
        <div v-for="s in SECTIONS" :key="s.key" class="sb-group">
          <GlassNavigationItem
            :label="s.label"
            :icon="ICONS[s.key]"
            :on="active === s.key"
            :badge="s.key === 'tools' && alertBadge > 0 ? alertBadge : ''"
            :title="s.label"
            @select="pickSection(s)"
          />
        </div>
      </nav>

      <div class="sb-foot">
        <div class="sb-weather" title="本地天气">
          <svg viewBox="0 0 24 24" aria-hidden="true"><path :d="ICONS.weather"/></svg>
          <template v-if="weather && weather.ok">
            <b>{{ weather.temp }}°C</b><span>{{ weather.city }}</span>
          </template>
          <span v-else class="sb-weather-dim">—</span>
        </div>
        <div class="sb-tools">
          <GlassIconButton v-for="f in FOOT" :key="f.key" :title="f.label" :aria-label="f.label"
                           :size="34" :radius="10" :on="active === f.key"
                           @click="pickSection(f)">
            <svg viewBox="0 0 24 24" aria-hidden="true"><path :d="ICONS[f.key]"/></svg>
          </GlassIconButton>
        </div>
        <div class="sb-online" title="当前登录状态">
          <span class="sb-online-dot" aria-hidden="true"></span>在线
          <GlassIconButton title="退出登录" aria-label="退出登录" :size="28" :radius="9" @click="doLogout">
            <svg viewBox="0 0 24 24" aria-hidden="true"><path :d="ICONS.out"/></svg>
          </GlassIconButton>
        </div>
      </div>
    </aside>
    <div v-if="sbOpen" class="sb-mask" @click="sbOpen = false"></div>

    <div class="space-main">
      <header class="space-top">
        <GlassIconButton title="菜单" aria-label="打开菜单" :size="34" :radius="10" plain @click="sbOpen = !sbOpen">
          <svg viewBox="0 0 24 24" aria-hidden="true"><path :d="ICONS.menu"/></svg>
        </GlassIconButton>

        <div class="top-search" ref="searchWrap">
          <!-- 泡膜搜索框：soap-bubble Vue 移植（ReactDrops 许可，End Product 集成），逻辑仍走原 onQuery -->
          <div class="ts-pop-wrap" @focusin="searchOpen = groups.length > 0">
            <SoapBubbleSearch v-model="query"
                              placeholder="搜索内容… (Ctrl + K)"
                              aria-label="搜索空间内容"
                              @update:modelValue="onQuery" />
            <SoapBubbleMenu :open="searchOpen" class="ts-pop-menu">
              <template #panel>
                <p v-if="searching" class="pop-hint">正在搜索…</p>
                <template v-else-if="groups.length">
                  <div v-for="g in groups" :key="g.type" class="pop-group">
                    <p class="pop-title">{{ g.label || g.type }}</p>
                    <!-- 搜索结果行本体：列表行不迁 GlassButton -->
                    <button v-for="(it, i) in g.items" :key="i" type="button" class="pop-item" data-plain
                            @click="openHit(it)">{{ it.title || it.name || '(无标题)' }}</button>
                  </div>
                </template>
                <p v-else class="pop-hint">没有匹配结果。</p>
              </template>
            </SoapBubbleMenu>
          </div>
        </div>

        <div class="top-clock"><b>{{ clock }}</b><span>{{ today }}</span></div>

        <div class="top-actions">
          <GlassIconButton title="提醒中心" aria-label="提醒中心" :size="34" :radius="10" plain @click="go('/space/alerts')">
            <svg viewBox="0 0 24 24" aria-hidden="true"><path :d="ICONS.bell"/></svg>
            <em v-if="alertBadge > 0" class="sb-badge top-badge">{{ alertBadge > 99 ? '99+' : alertBadge }}</em>
          </GlassIconButton>
          <GlassIconButton :title="fullscreen ? '退出全屏' : '进入全屏'" :aria-label="fullscreen ? '退出全屏' : '进入全屏'"
                           :size="34" :radius="10" plain @click="toggleFullscreen">
            <svg viewBox="0 0 24 24" aria-hidden="true"><path :d="fullscreen ? ICONS.shrink : ICONS.full"/></svg>
          </GlassIconButton>
        </div>
      </header>

      <!-- 二级页签：承载原折叠菜单里的子项，保证扁平一级导航下入口不丢 -->
      <nav v-if="curSection && curSection.items.length > 1" class="space-subnav"
           :aria-label="curSection.label + ' 子导航'">
        <div ref="subnavRef" class="subnav-track" :class="{ 'fade-l': tabEdge.l, 'fade-r': tabEdge.r }"
             @scroll.passive="syncTabEdge">
          <!-- 子导航分段：带 .on 选中态，保留原配方不迁 -->
          <button v-for="it in curSection.items" :key="it.to" type="button"
                  class="subnav-item" :class="{ on: isOn(it.to) }" @click="go(it.to)">
            {{ it.label }}
            <em v-if="it.badge === 'alerts' && alertBadge > 0" class="sb-badge">{{ alertBadge > 99 ? '99+' : alertBadge }}</em>
          </button>
        </div>
      </nav>

      <main class="space-body" :class="{ 'no-dock': isAi }">
        <router-view v-slot="{ Component }">
          <component :is="Component" @unauthorized="onUnauthorized" />
        </router-view>
      </main>
    </div>

    <!-- 底部悬浮 Dock（AI 中心内隐藏）：Vue Bits Dock，放大镜 + 激活圆点 + 标签提示。
         定位用 fixed（组件默认 absolute，space-shell 是普通流容器会跟着页面滚走）。
         深色主题 token 由 space-light.css 第 4 节覆写成雪夜蓝黑色系。 -->
    <Dock v-if="!isAi" class="space-dock" position="bottom" theme="dark"
          :items="dockItems" :base-item-size="42" :magnification="62" :distance="150"
          :panel-height="64" :gap="10" :roundness="0.5" :auto-hide="false" />

    <ConfirmDialog />
  </div>
</template>

<style scoped>
/* 玻璃折射光场：与 PixelSnowBg 同策略 fixed + z-index:-1，DOM 序在其后故叠于雪层之上 */
.space-aurora {
  position: fixed;
  inset: 0;
  z-index: -1;
  pointer-events: none;
  background:
    radial-gradient(38% 30% at 18% 22%, rgb(99 102 241 / 0.20), transparent 70%),
    radial-gradient(30% 26% at 78% 16%, rgb(34 211 238 / 0.14), transparent 70%),
    radial-gradient(34% 30% at 62% 82%, rgb(167 139 250 / 0.16), transparent 70%),
    radial-gradient(26% 22% at 30% 70%, rgb(56 189 248 / 0.10), transparent 70%);
}

/* ---------- 悬浮玻璃侧边栏 ---------- */
.space-sidebar {
  position: fixed; left: 16px; top: 16px; bottom: 16px; width: 198px; z-index: 60;
  display: flex; flex-direction: column;
  border-radius: var(--r-l);
  background: var(--glass-bg);
  -webkit-backdrop-filter: var(--glass-blur); backdrop-filter: var(--glass-blur);
  border: 1px solid var(--hairline);
  box-shadow: var(--shadow-1), var(--gbtn-rim);
  overflow: hidden;
}
.sb-brand { display: flex; align-items: center; gap: 12px; padding: 18px 16px 14px; }
.sb-avatar {
  width: 40px; height: 40px; flex: none; border-radius: 13px;
  display: grid; place-items: center;
  font-size: 17px; font-weight: 700; color: #fff;
  background: var(--accent-grad);
  box-shadow: 0 4px 12px color-mix(in srgb, var(--accent) 35%, transparent);
}
.sb-brand-text { display: flex; flex-direction: column; min-width: 0; }
.sb-brand-text b { font-size: 14.5px; font-weight: 700; color: var(--ink); letter-spacing: -.01em; }
.sb-brand-text span { font-size: 11px; color: var(--ink-3); margin-top: 1px; }

.sb-menu { flex: 1; min-height: 0; overflow-y: auto; padding: 6px 10px 8px; }
.sb-menu::-webkit-scrollbar { width: 5px; }
.sb-menu::-webkit-scrollbar-thumb { background: var(--hairline-strong); border-radius: 999px; }
.sb-group { margin-bottom: 6px; }
.sb-item {
  width: 100%; display: flex; align-items: center; gap: 10px;
  padding: 9px 12px; border: none; border-radius: var(--r-s);
  background: none; color: var(--ink-2); font-size: 13.5px;
  cursor: pointer; transition: background .15s, color .15s;
}
.sb-item svg { width: 19px; height: 19px; flex: none; fill: none; stroke: currentColor; stroke-width: 1.7; stroke-linecap: round; stroke-linejoin: round; }
.sb-item:hover { background: var(--gbtn-bg-soft); color: var(--ink); }
.sb-item.on {
  background: var(--accent-grad); color: #fff;
  box-shadow: 0 4px 14px color-mix(in srgb, var(--accent) 40%, transparent);
}
.sb-item.on svg { stroke: #fff; }
.sb-label { flex: 1; text-align: left; }
.sb-caret { width: 14px; height: 14px; flex: none; fill: none; stroke: currentColor; stroke-width: 2; opacity: .6; transition: transform .18s var(--ease); }
.sb-caret.open { transform: rotate(90deg); }
.sb-badge {
  min-width: 17px; padding: 0 5px; margin-left: auto;
  border-radius: 999px; background: var(--danger); color: #fff;
  font-size: 10px; font-style: normal; line-height: 15px; text-align: center;
  font-variant-numeric: tabular-nums;
}
.sb-item.on .sb-badge { background: #fff; color: var(--accent); }

.sb-sub { padding: 2px 0 6px 26px; }
.sb-sub-item {
  display: flex; align-items: center; justify-content: space-between; gap: 8px;
  width: 100%; padding: 6px 10px; border: none; border-radius: 8px;
  background: none; color: var(--ink-3); font-size: 12.5px; text-align: left;
  cursor: pointer; transition: background .14s, color .14s;
}
.sb-sub-item:hover { background: var(--gbtn-bg-soft); color: var(--ink); }
.sb-sub-item.is-active { background: var(--gbtn-tint-accent); color: var(--accent); font-weight: 600; }

.sb-foot {
  padding: 12px 16px 14px; border-top: 1px solid var(--hairline);
  display: flex; flex-direction: column; gap: 8px;
}
.sb-weather { display: flex; align-items: center; gap: 7px; font-size: 12.5px; color: var(--ink-2); }
.sb-weather svg { width: 17px; height: 17px; flex: none; fill: none; stroke: var(--accent); stroke-width: 1.7; stroke-linecap: round; stroke-linejoin: round; }
.sb-weather b { font-weight: 600; color: var(--ink); font-variant-numeric: tabular-nums; }
.sb-weather span { font-size: 11.5px; color: var(--ink-3); }
.sb-weather-dim { color: var(--ink-3); }
.sb-online { display: flex; align-items: center; gap: 7px; font-size: 12px; color: var(--ink-3); }
.sb-online-dot { width: 8px; height: 8px; border-radius: 50%; background: var(--ok); box-shadow: 0 0 0 3px color-mix(in srgb, var(--ok) 22%, transparent); }
.sb-logout {
  margin-left: auto; width: 26px; height: 26px; padding: 0; border: none; border-radius: 8px;
  background: none; color: var(--ink-3); cursor: pointer; display: grid; place-items: center;
}
.sb-logout svg { width: 15px; height: 15px; fill: none; stroke: currentColor; stroke-width: 1.8; stroke-linecap: round; stroke-linejoin: round; }
.sb-logout:hover { background: var(--gbtn-tint-danger); color: var(--danger); }

.sb-mask { display: none; }

/* ---------- 主区 ---------- */
.space-main { margin-left: 230px; min-height: 100vh; padding-right: 16px; display: flex; flex-direction: column; }
.space-top {
  position: sticky; top: 0; z-index: 30;
  display: flex; align-items: center; gap: 14px;
  padding: 11px 18px;
  background: var(--gbtn-bg);
  -webkit-backdrop-filter: var(--glass-blur-thin); backdrop-filter: var(--glass-blur-thin);
  box-shadow: inset 0 -1px 0 var(--hairline);
}
.top-search { flex: 1; max-width: 520px; position: relative; }
.top-clock { display: flex; align-items: baseline; gap: 9px; margin-left: auto; }
.top-clock b { font-size: 16px; font-weight: 600; font-variant-numeric: tabular-nums; color: var(--ink); }
.top-clock span { font-size: 12px; color: var(--ink-3); }
.top-actions { display: flex; align-items: center; gap: 6px; }
.top-icon {
  position: relative;
  width: 34px; height: 34px; padding: 0; border: none; border-radius: 10px;
  background: var(--gbtn-bg); box-shadow: var(--gbtn-rim);
  color: var(--ink-2); cursor: pointer;
  display: grid; place-items: center;
}
.top-icon svg { width: 17px; height: 17px; fill: none; stroke: currentColor; stroke-width: 1.7; stroke-linecap: round; stroke-linejoin: round; }
.top-icon:hover { background: var(--gbtn-bg-hover); color: var(--ink); }
.top-icon .sb-badge { position: absolute; top: -4px; right: -4px; margin: 0; }
.sb-toggle { display: none; }

.space-body { flex: 1; min-height: 0; }

/* ---------- 底部 Dock ----------
   2026-12-08：已换成 Vue Bits Dock 组件（见 components/vue-bits/Dock.vue），
   定位/主题/尺寸全部由该组件 + space-light.css 第 4 节接管。
   旧 .dock-btn / .dock-divider 样式随组件一并废弃（.dock-btn 仍被
   AiAssistantPanel 使用，定义在那边，不受影响）。 */

/* ---------- 响应式 ---------- */
@media (max-width: 960px) {
  .space-sidebar {
    left: 0; top: 0; bottom: 0; width: 250px;
    border-radius: 0 var(--r-l) var(--r-l) 0; border-left: none;
    transform: translateX(-105%); transition: transform .22s var(--ease);
  }
  .space-sidebar.open { transform: translateX(0); }
  .sb-mask {
    display: block; position: fixed; inset: 0; z-index: 55;
    background: rgba(16, 24, 40, .32);
    -webkit-backdrop-filter: blur(2px); backdrop-filter: blur(2px);
  }
  .space-main { margin-left: 0; padding-right: 0; }
  .sb-toggle { display: grid; }
  .top-clock span { display: none; }
}
@media (max-width: 640px) {
  .top-clock b { font-size: 14px; }
  /* Dock 尺寸由组件 observeFit 自适应窄屏，无需再手动缩 */
}

@media (prefers-reduced-motion: reduce) {
  .dock-btn, .sb-caret, .space-sidebar { transition: none; }
}

/* 泡膜搜索弹层：菜单面板撑满搜索框宽度（面板本体 absolute 于菜单根） */
.ts-pop-wrap { position: relative; }
.top-search :deep(.ts-pop-menu) { display: block; width: 100%; }
.top-search :deep(.soap-bubble-menu-panel) { left: 0; right: 0; min-width: 0; }
</style>
