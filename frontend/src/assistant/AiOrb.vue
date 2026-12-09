<script setup>
/**
 * AiOrb —— 悬浮式球形助手主体
 *
 * 三层叠合，顺序不能换：
 *   ① AiOrbFace   （最底）面部屏 + 眼睛
 *   ② AiOrbEffects（其上）玻璃壳 + 轨道 + 粒子，正面 alpha≈0.06
 *   ③ 高光/投影   （最上）一层极淡的镜面反光，补足"球面是凸的"
 *
 * 因为玻璃壳正面几乎全透，①能透出来，视觉上就是"隔着水晶罩看里面的脸"。
 *
 * 视觉状态（mood）由真实 AI 生命周期派生，不改 state-machine.js：
 *   success / greeting / notification → happy
 *   responding（speaking 旧名）        → speaking
 *   其余按同名映射；idle 静置超时 → sleeping；three 未就绪 → loading
 * 所以"睡觉"和"加载"不会污染业务状态机的优先级表，P30 契约测试不受影响。
 */
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import AiOrbFace from './AiOrbFace.vue'
import AiOrbEffects from './AiOrbEffects.vue'

const props = defineProps({
  status: { type: String, default: 'idle' },
  pulseAt: { type: Number, default: 0 },
  size: { type: Number, default: 136 },
  /** 拖动中：关掉浮动与放大，否则球会跟手指打架 */
  dragging: { type: Boolean, default: false },
  /** 悬停由外层 button 上报——本组件 pointer-events 为 none，收不到鼠标事件 */
  hover: { type: Boolean, default: false },
})

/** 静置多久进入休眠。宁可晚一点——频繁睡/醒比不睡更烦人。 */
const SLEEP_AFTER = 75000

const ready = ref(false)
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
  if (!ready.value) return 'loading'          // three 还在加载/首帧未出
  const s = props.status
  if (s === 'error') return 'error'
  if (s === 'thinking') return 'thinking'
  if (s === 'listening') return 'listening'
  if (s === 'responding' || s === 'speaking') return 'speaking'
  if (s === 'success' || s === 'greeting' || s === 'notification') return 'happy'
  if (sleeping.value) return 'sleeping'
  return 'idle'
})

onMounted(() => {
  if (props.status === 'idle') armSleep()
})
onBeforeUnmount(clearIdle)

/* 供 Dock 在面板打开时唤醒 */
defineExpose({ wake })
</script>

<template>
  <div class="ai-orb" :class="['mood-' + mood, { 'is-hover': hover, 'is-drag': dragging }]"
       :style="{ '--orb-size': size + 'px' }">
    <div class="orb-stage">
      <!-- ① 面部（在玻璃壳下方） -->
      <div class="orb-face" aria-hidden="true">
        <AiOrbFace :mood="mood" />
      </div>

      <!-- ② 玻璃壳 / 轨道 / 粒子 -->
      <AiOrbEffects :status="mood" :pulse-at="pulseAt" :size="size" @ready="ready = true" />

      <!-- ③ 镜面反光与星芒：参考图玻璃罩上散着几枚四角星 -->
      <span class="orb-glint" aria-hidden="true"></span>
      <span class="orb-spark spark-a" aria-hidden="true"></span>
      <span class="orb-spark spark-b" aria-hidden="true"></span>
      <span class="orb-spark spark-c" aria-hidden="true"></span>

      <!-- 自由漂浮的玻璃泡：不挂在环上，参考图里它们散在球体四周 -->
      <span class="orb-bubble bubble-a" aria-hidden="true"></span>
      <span class="orb-bubble bubble-b" aria-hidden="true"></span>
      <span class="orb-bubble bubble-c" aria-hidden="true"></span>
    </div>
  </div>
</template>

<style scoped>
.ai-orb {
  position: relative;
  width: var(--orb-size);
  height: var(--orb-size);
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
  width: 100%;
  height: 100%;
  animation: orbFloat 6.4s ease-in-out infinite;
  transition: transform .45s cubic-bezier(.34, 1.45, .5, 1), filter .4s ease;
}
@keyframes orbFloat {
  0%, 100% { transform: translateY(0); }
  50%      { transform: translateY(-5px); }
}

.ai-orb.is-hover .orb-stage {
  filter: brightness(1.06) saturate(1.08);
}
/* 拖动时不能有浮动位移：外层已经用 left/top 定位 */
.ai-orb.is-drag .orb-stage { animation: none; }

/* 参考图没有底座：球体靠星环与卫星泡表达悬浮，不再画地面光锥。 */

/* 面部层铺满容器：viewBox 100×100 中屏幕 rx=19，
   而球体占容器 53%，所以屏幕宽 ≈ 球径的 72%——与参考图比例一致 */
.orb-face {
  position: absolute;
  inset: 0;
  z-index: 1;
  transition: filter .5s ease, opacity .5s ease;
}
/* 休眠：整体压暗，但不消失 */
.ai-orb.mood-sleeping .orb-face { filter: brightness(.45) saturate(.85); }
.ai-orb.mood-sleeping .orb-stage { animation-duration: 9s; }

/* 错误态只做轻微提饱和：颜色由眼睛本身负责，
   整层 hue-rotate 会把青色屏幕转成绿调 */
.ai-orb.mood-error .orb-face { filter: saturate(1.08); }

/* ② 玻璃层：canvas 必须盖在面部之上 */
.ai-orb :deep(.orb-fx) {
  position: absolute;
  inset: 0;
  z-index: 2;
}

/* ③ 镜面反光：左上那一小片锐利高光，玻璃的"锐度"靠它 */
.orb-glint {
  position: absolute;
  left: 27%; top: 21%;
  width: 17%; height: 12%;
  border-radius: 50%;
  background: radial-gradient(closest-side, rgba(255, 255, 255, .95), rgba(255, 255, 255, .35) 58%, transparent 78%);
  filter: blur(1.2px);
  transform: rotate(-24deg);
  z-index: 3;
  opacity: .92;
  pointer-events: none;
}
.ai-orb.mood-sleeping .orb-glint { opacity: .35; }
.ai-orb.mood-loading .orb-glint { opacity: .6; }

/* 四角星芒：参考图玻璃罩上散着几枚，纯 CSS clip-path，不进 WebGL 场景 */
.orb-spark {
  position: absolute;
  z-index: 3;
  background: #ffffff;
  clip-path: polygon(50% 0%, 57% 43%, 100% 50%, 57% 57%, 50% 100%, 43% 57%, 0% 50%, 43% 43%);
  filter: drop-shadow(0 0 4px rgba(190, 240, 255, .95))
          drop-shadow(0 0 9px rgba(110, 200, 255, .65));
  opacity: .9;
  animation: sparkTwinkle 3.6s ease-in-out infinite;
  pointer-events: none;
}
.spark-a { left: 58%; top: 18%; width: 9%; height: 9%; }
.spark-b { left: 27%; top: 66%; width: 6%; height: 6%; animation-delay: -1.2s; opacity: .82; }
.spark-c { left: 78%; top: 56%; width: 5%; height: 5%; animation-delay: -2.4s; opacity: .72; }
@keyframes sparkTwinkle {
  0%, 100% { transform: scale(.82); opacity: .45; }
  50%      { transform: scale(1.12); opacity: .95; }
}
.ai-orb.mood-sleeping .orb-spark { opacity: .2; animation: none; }

/* 自由玻璃泡：与环上卫星分开，散在球外，让画面更像参考图里的"行星系" */
.orb-bubble {
  position: absolute;
  z-index: 3;
  border-radius: 50%;
  background: radial-gradient(circle at 32% 28%, rgba(255,255,255,.92) 0%, rgba(214,244,255,.55) 22%, rgba(126,196,255,.28) 62%, rgba(165,150,255,.34) 100%);
  border: 1px solid rgba(230, 248, 255, .75);
  box-shadow: inset 0 0 6px rgba(255,255,255,.75), 0 0 10px rgba(130, 200, 255, .38);
  animation: bubbleFloat 7.2s ease-in-out infinite;
  pointer-events: none;
}
.bubble-a { left: 4%;  top: 26%; width: 11%; height: 11%; }
.bubble-b { right: 1%; bottom: 32%; width: 8%; height: 8%; animation-delay: -2.1s; }
.bubble-c { left: 18%; bottom: 1%; width: 9%; height: 9%; animation-delay: -4.3s; }
@keyframes bubbleFloat {
  0%, 100% { transform: translateY(0); opacity: .82; }
  50%      { transform: translateY(-6px); opacity: 1; }
}
.ai-orb.mood-sleeping .orb-bubble { opacity: .35; animation: none; }

@media (prefers-reduced-motion: reduce) {
  .orb-stage, .orb-spark, .orb-bubble { animation: none; }
}
</style>
