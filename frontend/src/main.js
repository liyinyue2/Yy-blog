import { createApp } from 'vue'
import App from './App.vue'
import router from './router'
import './styles/tokens.css'
import './styles/glass.css'
import './styles/page.css'
import './styles/admin.css'
import './styles/space.css'
import './styles/ai-center.css'
import './styles/music.css'
import './styles/music-material.css'
/* 后台专属视觉层（浅色液态果冻）：作用域限定在 .space-shell，须最后加载以覆盖 scoped 样式 */
import './styles/space-jelly.css'
/* 全站 Bubble UI 控件皮肤：必须最后加载，覆盖各页 scoped 控件样式 */
import './styles/bubble-skin.css'
/* 数字空间深色液态玻璃设计层：在皮肤之上重定表面与文字层级 */
import './styles/space-liquid.css'
import './styles/glass-tokens.css'
/* 液态玻璃基础层（Liquid-Glass-Vue 移植）：玻璃表面与高光 */
import './styles/liquid-glass.css'
/* 智序空间浅蓝淡紫液态玻璃最终视觉层：覆盖深色层，必须最后加载 */
import './styles/space-light.css'
/* MagicBento 卡片玻璃配方：覆盖组件 inline 主题变量（仅 .mb-glass 作用域） */
import './styles/magic-bento-glass.css'

/* 启动即应用主题偏好（界面设置里写入），避免首帧闪白 */
try {
  const mode = localStorage.getItem('theme') || 'auto'
  const dark = mode === 'dark' ||
    (mode === 'auto' && window.matchMedia && window.matchMedia('(prefers-color-scheme: dark)').matches)
  if (dark) document.documentElement.dataset.theme = 'dark'
} catch { /* 隐私模式忽略 */ }

const app = createApp(App)
app.use(router)
app.mount('#app')
