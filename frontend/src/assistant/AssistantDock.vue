<script setup>
/**
 * Y's Assistant 悬浮入口
 *
 * - 能量核心可拖动到视口任意位置，位置记在 localStorage，下次打开还在原处；
 * - 拖动与点击用位移阈值区分（<5px 视为点击），拖完不会误触发面板；
 * - 对话面板跟随球的位置展开：优先在球上方，放不下就落到下方，水平方向做边界钳制；
 * - 组件挂在 App.vue、位于 router-view 之外，路由切换不重建画布场景；
 * - 面板内嵌现有 SpaceAiChat，复用同一套接口 / 工具确认 / 流式回复。
 */
import { computed, defineAsyncComponent, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import AiOrb from './AiOrb.vue'
import AiAssistantPanel from './AiAssistantPanel.vue'
import { statusText } from './labels'

// 气泡只在真有事件时出现（首次出现最慢也要等 45s 的第一次轮询），
// 异步加载能把它和它的样式挪出主包；代价是首个气泡晚一帧。
const AssistantBubble = defineAsyncComponent(() => import('./AssistantBubble.vue'))

import { assistant } from './status'
import { isAuthed, onAuthChange } from '../api/client'
import { ensureSession } from './session'
import { reportContext } from './context'
import {
  bus as eventBus, start as startEvents, stop as stopEvents, closeBubble,
  setInAiCenter, flush as flushBubble, applySettings, pollOnce,
} from './events'

const STORE_KEY = 'assistant-orb-pos'
// 位置一律用像素（球心坐标）：拖动是像素位移，存百分比会在换算时引入误差，
// 表现为"拖到哪、松手后偏了半个球"
const DEFAULT_MARGIN = 96

const open = ref(false)
/** '' | 'settings' | 'memory'：设置与记忆共用同一个"跟随球"的浮层 */
const panel = ref('')
const mounted = ref(false)
const hover = ref(false)
const small = ref(false)
const dragging = ref(false)
const pos = ref({ x: 0, y: 0 })
const vp = ref({ w: 1440, h: 900 })
const orbRef = ref(null)

const view = assistant.view
const status = computed(() => view.status)
const pulseAt = computed(() => view.pulseAt)

/* 只在登录后的空间使用：公开博客面不打扰访客。
   AI 中心内部也不再显示悬浮球：页面本身就是对话与配置，
   悬浮球固定在右下角会压住输入框（实测遮住发送区与"清除密钥"勾选），
   属于纯遮挡而非入口，进入 AI 中心即隐藏。
   注意：球隐藏 ≠ 轮询停止 —— AI 中心里到达的事件走"注入对话流"分支。 */
const route = useRoute()
const router = useRouter()
const inAiCenter = computed(() => route.path.startsWith('/space/ai'))
/* isAuthed() 读的是 client.js 里的普通变量，不是响应式的：
   直接把它写进 computed 会导致「首次登录后球不出现，必须刷新」。
   用一个 ref 在每次路由落地时回填，把登录动作转成可观察的依赖。 */
const authedNow = ref(isAuthed())
const enabled = computed(() => authedNow.value && mounted.value && !inAiCenter.value)
/* 外壳尺寸：桌面 84 —— 点阵球心恒为 64（thinking-orbs 手调档位，不放大保锐利），
   84 留出 10px 光晕余量；移动端外壳 64 与球心齐平：84 仍会盖住快捷启动卡的图标行，
   64 在 390px 屏上约占 16%，且仍高于 44px 触控下限。 */
const orbSize = computed(() => (small.value ? 64 : 84))

/* ---------- 主动气泡 ---------- */
const bubble = computed(() => eventBus.current)
const bubbleStyle = computed(() => {
  if (!bubble.value) return {}
  const W = vp.value.w
  if (small.value) {
    // 移动端：底部单行条，与全屏面板互斥（面板打开时不显示气泡）
    if (open.value) return { display: 'none' }
    return { left: '10px', right: '10px', bottom: 'calc(env(safe-area-inset-bottom, 0px) + 12px)' }
  }
  const width = Math.min(340, W - 24)
  const half = orbSize.value / 2
  const left = Math.min(Math.max(12, pos.value.x - width / 2), W - width - 12)
  let top = pos.value.y - half - 12 - 76          // 优先放在球上方
  if (top < 12) top = pos.value.y + half + 12     // 放不下就落到球下方
  top = Math.min(Math.max(12, top), vp.value.h - 120)
  return { left: left + 'px', top: top + 'px', width: width + 'px' }
})

function onBubbleAction(item) {
  const to = item && item.action && item.action.to
  closeBubble()
  if (to) router.push(to).catch(() => {})
}

// 钳制的是"整个球"，不是球心：留出半宽 + 6px 间隙，拖到边缘时球仍完整可见
function clamp(p) {
  const half = orbSize.value / 2 + 6
  return {
    x: Math.min(vp.value.w - half, Math.max(half, p.x)),
    y: Math.min(vp.value.h - half, Math.max(half, p.y)),
  }
}

function defaultPos() {
  /* 移动端 Dock 底距 18 + 高度 64。lift 取 36 时，球底距 Dock 顶恰好 18px，
     与视口高度无关（y = h - 96 - 36，球底 = y + 32）。 */
  const lift = small.value ? 36 : 0
  return { x: vp.value.w - DEFAULT_MARGIN, y: vp.value.h - DEFAULT_MARGIN - lift }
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

function toggle() {
  open.value = !open.value
  if (open.value) panel.value = ''          // 开对话面板就收起设置/记忆，避免两块浮层叠在同一位
}

/** 子组件内部点了「设置 / 记忆 / 收起」后回传的目标面板 */
function onSetPanel(name) {
  panel.value = name
  if (name) open.value = false
}

/** 关闭对话与设置/记忆浮层（点遮罩时用） */
function closeAll() {
  open.value = false
  panel.value = ''
}

/** 设置保存后立刻生效：关掉总开关时由 events.applySettings 停轮询、清队列 */
function onSettingsSaved(settings) {
  applySettings(settings)
}

/* ---------- 面板跟随球 ---------- */
const panelStyle = computed(() => {
  if (small.value) return {}
  const W = vp.value.w
  const H = vp.value.h
  const w = Math.min(520, W - 52)
  const half = orbSize.value / 2
  const cx = pos.value.x
  const cy = pos.value.y
  const left = Math.min(Math.max(12, cx - w / 2), W - w - 12)
  /* 面板永远不压住球：
     ① 优先在球上方，高度按「球顶以上的可用空间」收缩；
     ② 球顶放不下最小高度时才落到球下方；
     球本体任何情况下都保持可见——点开助手后球消失会被当成"被面板吃掉"。 */
  const GAP = 14
  const MIN_H = 360
  const spaceAbove = cy - half - GAP - 12
  if (spaceAbove >= MIN_H) {
    const h = Math.min(660, spaceAbove)
    const top = Math.max(12, cy - half - GAP - h)
    return {
      left: left + 'px', top: top + 'px',
      width: w + 'px', height: h + 'px',
      right: 'auto', bottom: 'auto',
    }
  }
  const topBelow = Math.min(cy + half + GAP, H - MIN_H - 12)
  const h = Math.max(MIN_H, Math.min(660, H - topBelow - 12))
  return {
    left: left + 'px', top: topBelow + 'px',
    width: w + 'px', height: h + 'px',
    right: 'auto', bottom: 'auto',
  }
})

const orbStyle = computed(() => ({
  left: pos.value.x + 'px',
  top: pos.value.y + 'px',
  '--orb-size': orbSize.value + 'px',
}))

/* ---------- 生命周期 ---------- */
let stopRouterHook = null
let stopAuth = null

/** 路由落地后：上报上下文（去重在后端与 context.js 各一层）+ 维护轮询生命周期。 */
function onRouteDone(to) {
  authedNow.value = isAuthed()
  setInAiCenter((to.path || '').startsWith('/space/ai'))
  if (!isAuthed()) return
  ensureSession()
  // 上报完成立刻补拉一次：问候/上下文事件是**这次上报**产生的，
  // 等 45s 后的下一轮就会让用户进站后沉默很久（实测最坏 45s）。
  reportContext(to)
    .then(() => pollOnce())
    .catch(() => {})
  if (!eventBus.running) startEvents()
  else flushBubble()
}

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
  stopAuth = onAuthChange(v => { authedNow.value = v })

  // 轮询与路由上报：登录后才启动；登录页登录成功后由 afterEach 兜底启动
  stopRouterHook = router.afterEach(onRouteDone)
  setInAiCenter(inAiCenter.value)
  if (isAuthed()) {
    ensureSession()
    startEvents()
    // 冷启动：先上报（生成问候），成功即补拉，气泡不用等 45s 的下一轮
    reportContext(route).then(() => pollOnce()).catch(() => {})
  }
})
onBeforeUnmount(() => {
  window.removeEventListener('resize', onResize)
  window.removeEventListener('keydown', onKey)
  window.removeEventListener('pointermove', onPointerMove)
  if (stopRouterHook) {
    stopRouterHook()
    stopRouterHook = null
  }
  if (stopAuth) {
    stopAuth()
    stopAuth = null
  }
  stopEvents()          // clearTimeout + removeEventListener('visibilitychange')
})

watch(open, v => {
  document.documentElement.style.setProperty('--assistant-open', v ? '1' : '0')
  // 打开对话面板时收起气泡：面板里能看到同一件事，没必要两处都占着屏幕
  if (v && eventBus.current) closeBubble()
  // 面板打开说明人在跟它说话，休眠中的球该醒了
  if (v) orbRef.value?.wake()
})
</script>

<template>
  <div v-if="enabled" class="assistant-layer"
       :class="{ 'is-small': small, 'is-open': open, 'is-dragging': dragging }">
    <!-- 遮罩：面板打开时压暗页面，避免背后工作台内容从边缘露出来变成"字碎片" -->
    <transition name="dock-fade">
      <div v-if="open || panel" class="dock-mask" @click="closeAll"></div>
    </transition>

    <!-- 对话面板与设置/记忆浮层：同一位置、同一材质，互不叠加 -->
    <AiAssistantPanel :open="open" :panel="panel" :status="status"
                      :panel-style="panelStyle" :small="small"
                      @close="closeAll" @set-panel="onSetPanel" @saved="onSettingsSaved" />

    <!-- 主动气泡：跟随球的位置，同时最多 1 条 -->
    <AssistantBubble v-if="bubble" :event="bubble" :style="bubbleStyle"
                     @close="closeBubble" @action="onBubbleAction" />

    <!-- AI Orb：可拖动，位置持久化；面板打开时球保留在原位，面板在它上方/下方展开 -->
    <button type="button" class="orb-btn" :class="{ 'is-hover': hover }" :style="orbStyle"
            :aria-expanded="open" aria-label="打开 Y's Assistant（可拖动）"
            @pointerdown="onPointerDown" @click="onClick"
            @mouseenter="hover = true; orbRef?.wake()" @mouseleave="hover = false">
      <span class="orb-halo" aria-hidden="true"></span>
      <AiOrb ref="orbRef" :status="status" :pulse-at="pulseAt" :size="orbSize"
             :dragging="dragging" :hover="hover" />
      <span v-if="!open && statusText(status)" class="orb-label">{{ statusText(status) }}</span>
      <span v-else-if="!open" class="orb-label is-idle">AI</span>
    </button>
  </div>
</template>

<style scoped>
.assistant-layer { position: fixed; inset: 0; z-index: 70; pointer-events: none; }

/* 遮罩：面板打开时压暗并轻度模糊背景，让浮层成为唯一焦点，
   不再出现"背后工作台卡片被裁成字碎片"的杂乱 */
.dock-mask {
  position: fixed; inset: 0; z-index: 5;
  background: rgba(16, 24, 40, .30);
  -webkit-backdrop-filter: blur(4px); backdrop-filter: blur(4px);
  pointer-events: auto;
}
.dock-fade-enter-active, .dock-fade-leave-active { transition: opacity .2s var(--ease); }
.dock-fade-enter-from, .dock-fade-leave-to { opacity: 0; }

/* ---------- 能量核心 ---------- */
.orb-btn {
  position: fixed;
  z-index: 10;
  width: var(--orb-size, 180px); height: var(--orb-size, 180px);
  /* 用负 margin 把球心对到 left/top，而不用 translate(-50%,-50%)：
     全局按钮样式在 hover/active 时会给 transform（translateY(-1px)），
     一旦覆盖就会让球整体偏移半个身位——实测偏移正好 90px。 */
  margin-left: calc(var(--orb-size, 180px) / -2);
  margin-top: calc(var(--orb-size, 180px) / -2);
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
  position: absolute; inset: -22%;
  border-radius: 50%;
  background: radial-gradient(circle, rgba(180, 248, 255, .30) 0%, rgba(110, 190, 255, .20) 42%, rgba(180, 150, 255, .14) 62%, transparent 76%);
  animation: haloBreath 6.5s ease-in-out infinite;
  pointer-events: none;
}
@keyframes haloBreath {
  0%, 100% { opacity: .55; transform: scale(.96); }
  50% { opacity: .95; transform: scale(1.04); }
}

/* 球心画布只有 64、外壳 84：标签要落到球下沿之外，不能压着点阵环 */
.orb-label {
  position: absolute; bottom: -18px; left: 50%; transform: translateX(-50%);
  padding: 2px 9px; border-radius: 999px;
  font-size: 10.5px; letter-spacing: .04em;
  color: var(--ink-2);
  background: var(--glass-bg-strong);
  -webkit-backdrop-filter: var(--glass-blur-thin);
  backdrop-filter: var(--glass-blur-thin);
  box-shadow: var(--gbtn-rim);
  white-space: nowrap;
  pointer-events: none;
}
.orb-label.is-idle { opacity: .66; }

/* ---------- 移动端：面板全屏时隐藏球，避免压在输入框上 ---------- */
@media (max-width: 760px) {
  .is-open .orb-btn { display: none; }
}

@media (prefers-reduced-motion: reduce) {
  .orb-halo { animation: none; }
  .orb-btn { transition: none; }
}
</style>
