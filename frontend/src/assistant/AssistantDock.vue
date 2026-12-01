<script setup>
/**
 * Y's Assistant 悬浮入口
 *
 * - 常驻右下角，尺寸克制，不覆盖业务内容；
 * - 点击展开对话面板，内嵌现有 SpaceAiChat（复用同一套接口 / 工具确认 / 流式回复）；
 * - 组件挂在 App.vue，位于 router-view 之外，因此路由切换不会重建 Three.js 场景；
 * - 面板打开时能量核心保持在场，只是让位到面板下方，不销毁不重建。
 */
import { computed, defineAsyncComponent, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import AssistantOrb from './AssistantOrb.vue'

// 异步加载：SpaceAiChat 体积不小（含周报/知识关联面板），
// 静态引入会让路由懒加载失效并把它塞进主包。面板没打开时根本不需要它。
const SpaceAiChat = defineAsyncComponent(() => import('../space/SpaceAiChat.vue'))
import { assistant } from './status'
import { isAuthed } from '../api/client'

const open = ref(false)
const mounted = ref(false)
const hover = ref(false)
const small = ref(false)

const view = assistant.view
const status = computed(() => view.status)
const pulseAt = computed(() => view.pulseAt)

const STATUS_TEXT = {
  idle: '',
  listening: '已接收',
  thinking: '思考中',
  speaking: '回复中',
  success: '完成',
  error: '出错',
}

/* 只在登录后的空间使用：公开博客面不打扰访客 */
const enabled = computed(() => isAuthed() && mounted.value)

const onResize = () => { small.value = window.innerWidth < 760 }

onMounted(() => {
  mounted.value = true
  onResize()
  window.addEventListener('resize', onResize)
})
onBeforeUnmount(() => window.removeEventListener('resize', onResize))

/* 展开时把焦点交给对话输入框，Esc 收起 */
function toggle() {
  open.value = !open.value
}

function onKey(e) {
  if (e.key === 'Escape' && open.value) open.value = false
}
onMounted(() => window.addEventListener('keydown', onKey))
onBeforeUnmount(() => window.removeEventListener('keydown', onKey))

/* 路由变化时若面板打开，保持打开（用户可能想边走边问）；
   但会话组件自身会在首次挂载时拉列表，这里不需要额外处理。 */
watch(open, v => {
  document.documentElement.style.setProperty('--assistant-open', v ? '1' : '0')
})
</script>

<template>
  <div v-if="enabled" class="assistant-dock" :class="{ 'is-open': open, 'is-small': small }">
    <!-- 对话面板 -->
    <transition name="dock-pop">
      <section v-if="open" class="dock-panel lg-panel" role="dialog" aria-label="Y's Assistant">
        <header class="dock-head">
          <div class="dock-title">
            <span class="dot" :class="'is-' + status"></span>
            <b>Y's Assistant</b>
            <em v-if="STATUS_TEXT[status]">{{ STATUS_TEXT[status] }}</em>
          </div>
          <div class="dock-ops">
            <button type="button" class="dock-btn" title="收起" @click="open = false">收起</button>
          </div>
        </header>
        <div class="dock-body">
          <SpaceAiChat />
        </div>
      </section>
    </transition>

    <!-- 能量核心：始终在场 -->
    <button type="button" class="orb-btn" :class="{ 'is-hover': hover }"
            :style="{ '--orb-size': (small ? 104 : 136) + 'px' }"
            :aria-expanded="open" aria-label="打开 Y's Assistant"
            @click="toggle" @mouseenter="hover = true" @mouseleave="hover = false">
      <span class="orb-halo" aria-hidden="true"></span>
      <AssistantOrb :status="status" :pulse-at="pulseAt" :size="small ? 104 : 136" />
      <span v-if="!open && STATUS_TEXT[status]" class="orb-label">{{ STATUS_TEXT[status] }}</span>
      <span v-else-if="!open" class="orb-label is-idle">AI</span>
    </button>
  </div>
</template>

<style scoped>
.assistant-dock {
  position: fixed;
  right: 26px;
  bottom: 26px;
  z-index: 70;
  display: flex;
  flex-direction: column;
  align-items: flex-end;
  gap: 14px;
  pointer-events: none;
}
.assistant-dock.is-small { right: 14px; bottom: 14px; }

/* ---------- 能量核心按钮 ---------- */
.orb-btn {
  position: relative;
  width: var(--orb-size, 136px); height: var(--orb-size, 136px);
  padding: 0; border: none; background: none;
  border-radius: 50%;
  cursor: pointer;
  pointer-events: auto;
  display: grid; place-items: center;
  /* 一层极淡的深色衬底：无论压在白色卡片还是彩色渐变上，能量核心都能立住 */
  background: radial-gradient(circle at 50% 50%, rgba(12, 22, 40, .06) 0%, rgba(12, 22, 40, .03) 45%, transparent 68%);
  transition: transform .35s cubic-bezier(.3, 1.4, .45, 1), filter .35s var(--ease);
  filter: drop-shadow(0 10px 28px rgba(24, 70, 160, .22));
}
.is-small .orb-btn { --orb-size: 104px; }
.orb-btn.is-hover { transform: translateY(-3px) scale(1.045); filter: drop-shadow(0 16px 40px rgba(60, 140, 255, .38)); }
.orb-btn:focus-visible { outline: 2px solid var(--accent); outline-offset: 6px; }

.orb-halo {
  position: absolute; inset: -16%;
  border-radius: 50%;
  background: radial-gradient(circle, rgba(77, 255, 224, .16) 0%, rgba(46, 123, 255, .10) 45%, transparent 70%);
  animation: haloBreath 6.5s ease-in-out infinite;
  pointer-events: none;
}
@keyframes haloBreath {
  0%, 100% { opacity: .55; transform: scale(.96); }
  50% { opacity: .95; transform: scale(1.04); }
}

.orb-label {
  position: absolute; bottom: -2px; left: 50%; transform: translateX(-50%);
  padding: 2px 9px; border-radius: 999px;
  font-size: 10.5px; letter-spacing: .04em;
  color: var(--ink-2);
  background: var(--glass-bg-strong);
  backdrop-filter: var(--glass-blur-thin);
  -webkit-backdrop-filter: var(--glass-blur-thin);
  box-shadow: var(--gbtn-rim);
  white-space: nowrap;
}
.orb-label.is-idle { opacity: .66; }

/* ---------- 对话面板 ---------- */
.dock-panel {
  pointer-events: auto;
  width: min(520px, calc(100vw - 52px));
  height: min(660px, calc(100vh - 190px));
  display: flex; flex-direction: column;
  border-radius: 18px;
  overflow: hidden;
  /* 面板必须足够实：它浮在内容卡片之上，太透会让两层文字互相干扰 */
  background: rgba(255, 255, 255, .93);
  backdrop-filter: var(--glass-blur);
  -webkit-backdrop-filter: var(--glass-blur);
  border: 1px solid var(--hairline);
  box-shadow: 0 24px 64px rgba(16, 24, 40, .22);
}
.dock-head {
  display: flex; align-items: center; justify-content: space-between;
  gap: 10px; padding: 11px 14px;
  border-bottom: 1px solid var(--hairline);
}
.dock-title { display: flex; align-items: center; gap: 8px; font-size: 12.5px; }
.dock-title b { font-weight: 600; }
.dock-title em { font-style: normal; font-size: 11px; color: var(--ink-3); }
.dot { width: 7px; height: 7px; border-radius: 50%; background: var(--ink-3); }
.dot.is-thinking { background: #d99a35; box-shadow: 0 0 0 3px rgba(217, 154, 53, .18); }
.dot.is-speaking, .dot.is-listening { background: var(--accent); box-shadow: 0 0 0 3px rgba(10, 132, 255, .18); }
.dot.is-success { background: var(--ok); }
.dot.is-error { background: var(--danger); }

.dock-btn {
  border: none; border-radius: 8px; padding: 5px 11px;
  font-size: 11.5px; color: var(--ink-2); cursor: pointer;
  background: var(--gbtn-bg); box-shadow: var(--gbtn-rim);
}
.dock-btn:hover { background: var(--gbtn-bg-hover); }

.dock-body { flex: 1; min-height: 0; overflow: hidden; background: transparent; }

/* SpaceAiChat 原本是整页三列布局（240px 会话栏 + 消息区），
   在 520px 面板里会把消息区挤到 216px、气泡溢出面板。
   这里收成单列并隐藏会话栏：面板定位是"随手问一句"，
   完整会话管理仍在 /space/ai/chat。 */
.dock-body :deep(.ai-page) { height: 100%; min-height: 0; background: transparent; }
.dock-body :deep(.ai-page-inner) {
  grid-template-columns: minmax(0, 1fr) !important;
  padding: 0; gap: 0;
}
.dock-body :deep(.conv-panel) { display: none !important; }
.dock-body :deep(.chat-scroll) { padding: 14px 16px 8px; }
.dock-body :deep(.composer) { padding: 0 12px 12px; }

.dock-pop-enter-active, .dock-pop-leave-active {
  transition: opacity .22s var(--ease), transform .28s cubic-bezier(.3, 1.3, .45, 1);
}
.dock-pop-enter-from, .dock-pop-leave-to { opacity: 0; transform: translateY(14px) scale(.985); }

/* ---------- 移动端：面板全屏 ---------- */
@media (max-width: 760px) {
  .dock-panel {
    position: fixed; inset: 0;
    width: 100vw; height: 100vh;
    border-radius: 0;
    z-index: 90;
  }
  .is-open .orb-btn { display: none; }
}

@media (prefers-reduced-motion: reduce) {
  .orb-halo { animation: none; }
  .orb-btn { transition: none; }
}
</style>
