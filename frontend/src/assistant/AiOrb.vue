<script setup>
/**
 * AiOrb —— 悬浮式球形助手主体（2D 点阵球）
 *
 * 球体视觉由第三方组件 thinking-orbs（MIT）提供：九套手调状态的 2D canvas 点阵球。
 * 本文件只负责四件事：
 *   ① 由业务状态（state-machine.js 的 8 态）派生 mood，不改状态机本身；
 *   ② mood → thinking-orbs 状态映射（ORB_STATE_MAP，见下表）；
 *   ③ React 岛托管：createRoot 渲染 ThinkingOrb、props 变化重渲染、卸载时销毁
 *      （接法与 SpaceBubble.vue 的 soap-bubble 岛一致）；
 *   ④ 外层包装提供漂浮 / hover 放大 / 拖动停浮 / 休眠压暗的 CSS 动效。
 *
 * 旧 Three.js 三件套（AiOrbFace 面部屏 + AiOrbEffects 玻璃壳）已随本次重构删除；
 * 孤儿文件 AssistantOrb.vue（第一代能量核心）本就无人引用，原样保留作历史参考。
 *
 * thinking-orbs 的尺寸是 64/32/20 三档手调设计（非等比缩放），因此画布恒用 64 且
 * 不做 CSS 放大：点阵在任意屏幕都保持锐利。Dock 的外壳尺寸（桌面 84 / 移动 64）
 * 只决定拖动盒与光晕范围，球心画布始终是 64。
 */
import { createElement } from 'react'
import { createRoot } from 'react-dom/client'
import { ThinkingOrb } from 'thinking-orbs'
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'

const props = defineProps({
  status: { type: String, default: 'idle' },
  /** 保留以兼容 Dock 的调用点；点阵球用状态表达能量，不再消费增量时间戳 */
  pulseAt: { type: Number, default: 0 },
  size: { type: Number, default: 84 },
  /** 拖动中：关掉浮动与放大，否则球会跟手指打架 */
  dragging: { type: Boolean, default: false },
  /** 悬停由外层 button 上报——本组件 pointer-events 为 none，收不到鼠标事件 */
  hover: { type: Boolean, default: false },
})

/** 静置多久进入休眠。宁可晚一点——频繁睡/醒比不睡更烦人。 */
const SLEEP_AFTER = 75000

const sleeping = ref(false)

let idleTimer = null
const clearIdle = () => { clearTimeout(idleTimer); idleTimer = null }

function armSleep() {
  clearIdle()
  sleeping.value = false
  idleTimer = setTimeout(() => {
    if (props.status === 'idle' && !props.hover) sleeping.value = true
  }, SLEEP_AFTER)
}
/** 任何真实交互都唤醒：hover 进来、状态变化、面板打开 */
function wake() {
  if (sleeping.value) sleeping.value = false
  if (props.status === 'idle') armSleep()
}

watch(() => props.status, s => {
  if (s === 'idle') armSleep()
  else { clearIdle(); sleeping.value = false }
}, { immediate: true })

const mood = computed(() => {
  const s = props.status
  if (s === 'error') return 'error'
  if (s === 'thinking') return 'thinking'
  if (s === 'listening') return 'listening'
  if (s === 'responding' || s === 'speaking') return 'speaking'
  if (s === 'success' || s === 'greeting' || s === 'notification') return 'happy'
  if (sleeping.value) return 'sleeping'
  return 'idle'
})

/**
 * mood → thinking-orbs 九态映射（库有九态，本站用七态）：
 *   breathing  形变环，最安静          → idle / sleeping
 *   listening  波形                    → 用户按下发送
 *   searching  扫描经线                → 等首个 token
 *   composing  飘带流转（似语音流）     → 流式正文 / 问候
 *   connecting 星座自组、边上跑包      → 本轮完成 / 通知到达
 *   solving    打乱后咔哒归位（异常自修复）→ error
 * 库余 working / weaving / shaping 三态无对应业务语义，不用。
 */
const ORB_STATE_MAP = {
  idle: 'breathing',
  sleeping: 'breathing',
  listening: 'listening',
  thinking: 'searching',
  speaking: 'composing',
  happy: 'connecting',
  error: 'solving',
}
const orbState = computed(() => ORB_STATE_MAP[mood.value] || 'breathing')
/** 休眠时环的形变放慢到半速；其余 1x */
const orbSpeed = computed(() => (mood.value === 'sleeping' ? 0.45 : 1))

/* ---------- React 岛（接法同 SpaceBubble.vue） ---------- */
const host = ref(null)
let root = null

function renderIsland() {
  if (!root) return
  root.render(createElement(ThinkingOrb, {
    state: orbState.value,
    size: 64,                       // 库固定档位，不放大保锐利（见头注释）
    theme: 'auto',                 // 跟随 html[data-theme]（main.js/SpaceAppearance 维护）：深色面亮墨、浅色面暗墨
    speed: orbSpeed.value,
    'aria-label': 'Y\'s Assistant 状态：' + orbState.value,
  }))
}

onMounted(() => {
  if (props.status === 'idle') armSleep()
  root = createRoot(host.value)
  renderIsland()
})
onBeforeUnmount(() => {
  clearIdle()
  root?.unmount()
  root = null
})
watch([orbState, orbSpeed], renderIsland)

/* 供 Dock 在面板打开时唤醒 */
defineExpose({ wake })
</script>

<template>
  <div class="ai-orb" :class="['mood-' + mood, { 'is-hover': hover, 'is-drag': dragging }]">
    <div class="orb-stage">
      <div ref="host" class="orb-canvas"></div>
    </div>
  </div>
</template>

<style scoped>
.ai-orb {
  position: relative;
  width: 100%;
  height: 100%;
  display: grid;
  place-items: center;
  pointer-events: none;      /* 交互交给外层 button */
  /* 缩放必须放在这一层：.orb-stage 上有 float 动画，
     动画运行时会压掉同一元素上的 transform 声明，hover 放大就失效了 */
  transition: transform .45s cubic-bezier(.34, 1.45, .5, 1);
}
.ai-orb.is-hover { transform: scale(1.07); }

/* 浮动的是整颗球，UI 命中区域不跟着动，避免"球飘走了点不到" */
.orb-stage {
  position: relative;
  width: 64px;
  height: 64px;
  animation: orbFloat 6.4s ease-in-out infinite;
  transition: filter .4s ease;
}
@keyframes orbFloat {
  0%, 100% { transform: translateY(0); }
  50%      { transform: translateY(-5px); }
}
.ai-orb.is-hover .orb-stage { filter: brightness(1.04) saturate(1.05); }
/* 拖动时不能有浮动位移：外层已经用 left/top 定位 */
.ai-orb.is-drag .orb-stage { animation: none; }

/* 休眠：整体压暗但不消失，环的形变另由 speed 放慢 */
.ai-orb.mood-sleeping .orb-stage { animation-duration: 9s; filter: brightness(.62) saturate(.8); }

/* 岛内 canvas 由库自行设定 inline 宽高（64px、display block），这里只保证容器无余量 */
.orb-canvas { width: 64px; height: 64px; }
.orb-canvas :deep(canvas) { display: block; }

@media (prefers-reduced-motion: reduce) {
  .orb-stage { animation: none; }
}
</style>
