import { createRouter, createWebHistory } from 'vue-router'
import HomeView from './pages/HomeView.vue'
import SpaceShell from './space/SpaceShell.vue'
import SiteManager from './admin/SiteManager.vue'

/* 目标结构中尚未实装的分区：写明后端已有能力与缺口，而不是空壳占位 */
const plan = (label, phase, has, todo) => ({ component: () => import('./space/SpacePlanned.vue'), meta: { plan: { label, phase, has, todo } } })

const routes = [
  /* ---------- 公开个人博客：访客无需登录 ---------- */
  { path: '/', name: 'home', component: HomeView },
  { path: '/articles', name: 'articles', component: () => import('./pages/ArticlesView.vue') },
  { path: '/post/:slug', name: 'post', component: () => import('./pages/PostView.vue') },
  { path: '/library', name: 'library', component: () => import('./pages/LibraryView.vue') },
  { path: '/messages', name: 'messages', component: () => import('./pages/MessagesView.vue') },
  { path: '/music', name: 'music', component: () => import('./pages/MusicView.vue') },
  { path: '/about', name: 'about', component: () => import('./pages/AboutView.vue') },
  { path: '/links', name: 'links', component: () => import('./pages/LinksView.vue') },
  { path: '/page/:slug', name: 'page', component: () => import('./pages/PageView.vue') },

  /* ---------- 个人数字空间：登录后使用与管理 ---------- */
  {
    path: '/space', component: SpaceShell,
    children: [
      { path: '', redirect: '/space/dashboard' },
      { path: 'dashboard', name: 'space-dashboard', component: () => import('./space/SpaceDashboard.vue') },
      { path: 'alerts', name: 'space-alerts', component: () => import('./space/SpaceAlerts.vue') },

      // 网站管理（write 直接进文章面板并自动开编辑器；其余具体子项先于 :panel 匹配）
      { path: 'site/pages', name: 'space-pages', component: () => import('./space/SpacePages.vue') },
      { path: 'site/links', name: 'space-links', component: () => import('./space/SpaceLinks.vue') },
      { path: 'site/media', name: 'space-media', component: () => import('./space/SpaceMedia.vue') },
      { path: 'site/:panel', name: 'space-site', component: SiteManager, props: true },

      // 个人空间
      { path: 'notes', name: 'space-notes', component: () => import('./space/SpaceNotes.vue') },
      { path: 'files', name: 'space-files', component: () => import('./space/SpaceFiles.vue') },
      { path: 'projects-manage', name: 'space-projects', component: () => import('./space/SpaceProjects.vue') },
      { path: 'learning', name: 'space-learning', component: () => import('./space/SpaceLearning.vue') },

      // 效率工具
      { path: 'todos', name: 'space-todos', component: () => import('./space/SpaceTodos.vue') },
      { path: 'pomodoro', name: 'space-pomodoro', component: () => import('./space/SpacePomodoro.vue') },
      { path: 'bookmarks', name: 'space-bookmarks', component: () => import('./space/SpaceBookmarks.vue') },
      { path: 'bubble', name: 'space-bubble', component: () => import('./space/SpaceBubble.vue') },
      { path: 'calendar', name: 'space-calendar', component: () => import('./space/SpaceCalendar.vue') },

      // AI 中心
      { path: 'ai/chat', name: 'space-ai-chat', component: () => import('./space/SpaceAiChat.vue') },
      { path: 'ai/config', name: 'space-ai-config', component: SiteManager, props: { panel: 'ai-config' } },
      { path: 'ai/agents', name: 'space-ai-agents', component: () => import('./space/SpaceAgents.vue') },
      { path: 'ai/flows', name: 'space-ai-flows', component: () => import('./space/SpaceFlows.vue') },

      // 系统设置
      { path: 'profile', name: 'space-profile', component: () => import('./space/SpaceProfile.vue') },
      { path: 'account', name: 'space-account', component: () => import('./space/SpaceAccount.vue') },
      { path: 'appearance', name: 'space-appearance', component: () => import('./space/SpaceAppearance.vue') },
      { path: 'system', name: 'space-system', component: () => import('./space/SpaceSystem.vue') },
    ],
  },

  /* 旧后台入口：保持隐匿路径可用，落进数字空间的网站管理 */
  { path: '/yy-AviuuP3r', redirect: '/space/site/workspace' },
  { path: '/yy-AviuuP3r/:rest*', redirect: '/space/site/workspace' },

  /* 兜底 404 */
  { path: '/:pathMatch(.*)*', name: 'not-found', component: () => import('./pages/NotFound.vue') },
]

const router = createRouter({
  history: createWebHistory(),
  routes,
  scrollBehavior: () => ({ top: 0 }),
})

/* 旧 v2 静态地址兼容：文章详情按 slug 还原，其余页面回到对应 SPA 路由，
   避免历史外链与书签落到 404。 */
const LEGACY_PAGES = {
  '/index.html': '/',
  '/articles.html': '/articles',
  '/messages.html': '/messages',
  '/music.html': '/music',
  '/about.html': '/about',
  '/projects.html': '/library',
  '/subscribe.html': '/messages',
  '/space.html': '/space/dashboard',
}
router.beforeEach(to => {
  if (!to.path.endsWith('.html')) return true
  const post = to.path.match(/^\/post-(.+)\.html$/)
  if (post) return { path: '/post/' + post[1], replace: true }
  return { path: LEGACY_PAGES[to.path] || '/', replace: true }
})

/* 记录最近访问（工作台「最近访问」组件读取） */
const TITLES = {
  dashboard: '工作台', alerts: '提醒', notes: '知识库', files: '云文件', todos: '待办事项',
  pomodoro: '番茄钟', bubble: 'Bubble UI', system: '系统状态',
  workspace: '网站概览', articles: '文章列表', categories: '分类管理', tags: '标签管理', messages: '留言管理',
  links: '友链管理', pages: '页面管理', calendar: '日程', media: '媒体资源', learning: '学习记录',
  agents: '智能体角色',
  chat: 'AI 对话',
  config: 'AI 配置',
  flows: '工作流',
  subscribers: '订阅者', music: '音乐管理', playlists: '歌单', projects: '项目', cloud: '云盘', settings: '站点设置',
  audit: '审计日志', admins: '管理员', write: '写文章',
}
router.afterEach(to => {
  if (!to.path.startsWith('/space/')) return
  const key = to.params.panel || to.path.split('/').pop() || 'dashboard'
  const label = TITLES[key] || key
  const at = new Date().toLocaleTimeString('zh-CN', { hour: '2-digit', minute: '2-digit' })
  const list = JSON.parse(localStorage.getItem('space-recent') || '[]')
    .filter(x => x.to !== to.path)
  list.unshift({ to: to.path, label, at })
  localStorage.setItem('space-recent', JSON.stringify(list.slice(0, 8)))
})

export default router
