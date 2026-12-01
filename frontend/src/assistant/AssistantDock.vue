<script setup>
/**
 * Y's Assistant 悬浮入口
 *
 * - 能量核心可拖动到视口任意位置，位置记在 localStorage，下次打开还在原处；
 * - 拖动与点击用位移阈值区分（<5px 视为点击），拖完不会误触发面板；
 * - 对话面板跟随球的位置展开：优先在球上方，放不下就落到下方，水平方向做边界钳制；
 * - 组件挂在 App.vue、位于 router-view 之外，路由切换不重建 Three.js 场景；
 * - 面板内嵌现有 SpaceAiChat，复用同一套接口 / 工具确认 / 流式回复。
 */
import { computed, defineAsyncComponent, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import AssistantOrb from './AssistantOrb.vue'

// 异步加载：SpaceAiChat 体积不小（含周报/知识关联面板），
// 静态引入会让路由懒加载失效并把它塞进主包。面板没打开时根本不需要它。
const SpaceAiChat = defineAsyncComponent(() => import('../space/SpaceAiChat.vue'))

import { assistant } from './status'
import { isAuthed } from '../api/client'

const STORE_KEY = 'assistant-orb-pos'
// 位置一律用像素（球心坐标）：拖动是像素位移，存百分比会在换算时引入误差，
// 表现为"拖到哪、松手后偏了半个球"
const DEFAULT_MARGIN = 96

const open = ref(false)
const mounted = ref(false)
const hover = ref(false)
const small = ref(false)
const dragging = ref(false)
const pos = ref({ x: 0, y: 0 })
const vp = ref({ w: 1440, h: 900 })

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
const orbSize = computed(() => (small.value ? 104 : 136))

// 钳制的是"整个球"，不是球心：留出半宽 + 6px 间隙，拖到边缘时球仍完整可见
function clamp(p) {
  const half = orbSize.value / 2 + 6
  return {
    x: Math.min(vp.value.w - half, Math.max(half, p.x)),
    y: Math.min(vp.value.h - half, Math.max(half, p.y)),
  }
}

function defaultPos() {
  return { x: vp.value.w - DEFAULT_MARGIN, y: vp.value.h - DEFAULT_MARGIN }
}

/* ---------- 拖动 ---------- */
let dragState = null
let suppressClick = false

function onPointerDown(e) {
  if (e.pointerType === 'mouse' && e.button !== 0) return
  dragState = { sx: e.clientX, sy: e.clientY, ox: pos.value.x, oy: pos.value.y, moved: false }
  window.addEventListener('pointermove', onPointerMove, { passive: true })
  window.addEventListener('pointerup', onPointerUp, { once: true })
  window.addEventListener('pointercancel', onPointerUp, { once: true })
}

function onPointerMove(e) {
  if (!dragState) return
  const dx = e.clientX - dragState.sx
  const dy = e.clientY - dragState.sy
  if (!dragState.moved && Math.abs(dx) + Math.abs(dy) < 5) return
  dragState.moved = true
  dragging.value = true
  pos.value = clamp({ x: dragState.ox + dx, y: dragState.oy + dy })
}

function onPointerUp() {
  window.removeEventListener('pointermove', onPointerMove)
  const moved = dragState?.moved
  dragState = null
  dragging.value = false
  if (moved) {
    // 拖完把位置落盘，并压掉紧随其后的 click，避免误开面板
    try { localStorage.setItem(STORE_KEY, JSON.stringify(pos.value)) } catch { /* 隐私模式忽略 */ }
    suppressClick = true
    setTimeout(() => { suppressClick = false }, 0)
    return
  }
  toggle()
}

function onClick(e) {
  // 指针路径已在 pointerup 处理过；这里只服务键盘触发的 click
  if (suppressClick) { e.preventDefault(); e.stopPropagation(); return }
  if (e.detail === 0) toggle()
}

function toggle() { open.value = !open.value }

/* ---------- 面板跟随球 ---------- */
const panelStyle = computed(() => {
  if (small.value) return {}
  const W = vp.value.w
  const H = vp.value.h
  const w = Math.min(520, W - 52)
  const h = Math.min(660, H - 190)
  const half = orbSize.value / 2
  const cx = pos.value.x
  const cy = pos.value.y
  const left = Math.min(Math.max(12, cx - w / 2), W - w - 12)
  let top = cy - half - 14 - h
  if (top < 12) top = cy + half + 14
  top = Math.min(Math.max(12, top), H - h - 12)
  return {
    left: left + 'px',
    top: top + 'px',
    width: w + 'px',
    height: h + 'px',
    right: 'auto', bottom: 'auto',
  }
})

const orbStyle = computed(() => ({
  left: pos.value.x + 'px',
  top: pos.value.y + 'px',
  '--orb-size': orbSize.value + 'px',
}))

/* ---------- 生命周期 ---------- */
function onResize() {
  vp.value = { w: window.innerWidth, h: window.innerHeight }
  small.value = window.innerWidth < 760
  if (!pos.value.x && !pos.value.y) pos.value = defaultPos()
  pos.value = clamp(pos.value)
}

function onKey(e) {
  if (e.key === 'Escape' && open.value) open.value = false
}

onMounted(() => {
  mounted.value = true
  onResize()
  pos.value = defaultPos()
  try {
    const saved = JSON.parse(localStorage.getItem(STORE_KEY) || 'null')
    if (saved && Number.isFinite(saved.x) && Number.isFinite(saved.y)) {
      pos.value = clamp({ x: saved.x, y: saved.y })
    }
  } catch { /* 配置损坏时用默认位置 */ }
  window.addEventListener('resize', onResize)
  window.addEventListener('keydown', onKey)
})
onBeforeUnmount(() => {
  window.removeEventListener('resize', onResize)
  window.removeEventListener('keydown', onKey)
  window.removeEventListener('pointermove', onPointerMove)
})

watch(open, v => {
  document.documentElement.style.setProperty('--assistant-open', v ? '1' : '0')
})
</script>

<template>
  <div v-if="enabled" class="assistant-layer"
       :class="{ 'is-small': small, 'is-open': open, 'is-dragging': dragging }">
    <!-- 对话面板：跟随球的位置展开 -->
    <transition name="dock-pop">
      <section v-if="open" class="dock-panel" :style="panelStyle" role="dialog" aria-label="Y's Assistant">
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

    <!-- 能量核心：可拖动，位置持久化 -->
    <button type="button" class="orb-btn" :class="{ 'is-hover': hover }" :style="orbStyle"
            :aria-expanded="open" aria-label="打开 Y's Assistant（可拖动）"
            @pointerdown="onPointerDown" @click="onClick"
            @mouseenter="hover = true" @mouseleave="hover = false">
      <span class="orb-halo" aria-hidden="true"></span>
      <AssistantOrb :status="status" :pulse-at="pulseAt" :size="orbSize" />
      <span v-if="!open && STATUS_TEXT[status]" class="orb-label">{{ STATUS_TEXT[status] }}</span>
      <span v-else-if="!open" class="orb-label is-idle">AI</span>
    </button>
  </div>
</template>

<style scoped>
.assistant-layer { position: fixed; inset: 0; z-index: 70; pointer-events: none; }

/* ---------- 能量核心 ---------- */
.orb-btn {
  position: fixed;
  width: var(--orb-size, 136px); height: var(--orb-size, 136px);
  /* 用负 margin 把球心对到 left/top，而不用 translate(-50%,-50%)：
     全局按钮样式在 hover/active 时会给 transform（translateY(-1px)），
     一旦覆盖就会让球整体偏移半个身位——实测偏移正好 68px。 */
  margin-left: calc(var(--orb-size, 136px) / -2);
  margin-top: calc(var(--orb-size, 136px) / -2);
  padding: 0; border: none; background: none;
  border-radius: 50%;
  cursor: grab;
  pointer-events: auto;
  display: grid; place-items: center;
  touch-action: none;                      /* 移动端拖动不触发页面滚动 */
  transition: filter .3s var(--ease), opacity .2s var(--ease);
  filter: drop-shadow(0 10px 28px rgba(24, 70, 160, .22));
}
.orb-btn.is-hover { filter: drop-shadow(0 14px 38px rgba(60, 140, 255, .34)); }
.is-dragging .orb-btn { transform: none; }
.orb-btn:active { cursor: grabbing; }
.orb-btn:focus-visible { outline: 2px solid var(--accent); outline-offset: 6px; }
.is-dragging .orb-btn { transition: none; }
.is-dragging .orb-halo { animation: none; opacity: .8; }

.orb-halo {
  position: absolute; inset: -16%;
  border-radius: 50%;
  background: radial-gradient(circle, rgba(142, 242, 255, .18) 0%, rgba(99, 176, 255, .12) 45%, transparent 70%);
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
  pointer-events: none;
}
.orb-label.is-idle { opacity: .66; }

/* ---------- 对话面板 ---------- */
.dock-panel {
  position: fixed;
  pointer-events: auto;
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
   在面板里会把消息区挤到 216px、气泡溢出面板。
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
  transition: opacity .2s var(--ease), transform .26s cubic-bezier(.3, 1.3, .45, 1);
}
.dock-pop-enter-from, .dock-pop-leave-to { opacity: 0; transform: translateY(12px) scale(.985); }

/* ---------- 移动端：面板全屏 ---------- */
@media (max-width: 760px) {
  .dock-panel {
    position: fixed !important; inset: 0 !important;
    width: 100vw !important; height: 100vh !important;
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
