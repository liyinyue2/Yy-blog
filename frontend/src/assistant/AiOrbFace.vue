<script setup>
/**
 * AiOrbFace —— 面部显示屏与表情
 *
 * 结构分三层：
 *   1. 深蓝椭圆屏幕（贴片），带左上柔和高光，模拟"嵌入式显示屏"
 *   2. 胶囊眼（idle / thinking / speaking / listening / loading / error）
 *   3. 弧线眼（happy 上弯 ⌒⌒、sleeping 闭合 ︶︶）
 *
 * 只用两套眼睛图形交叉淡入，不做"每种表情一套结构"——
 * 表情可以变，脸的构造不能变，这是形象统一的底线。
 *
 * 全部为 SVG + CSS 动画，不依赖 canvas，缩放不失真。
 */
import { computed, useId } from 'vue'

const props = defineProps({
  /** idle | happy | thinking | speaking | listening | loading | sleeping | error */
  mood: { type: String, default: 'idle' },
})
const uid = useId()
const gid = computed(() => 'orbface-' + String(uid).replace(/[^a-zA-Z0-9_-]/g, ''))

/* 表情归属：happy 用上弯弧，sleeping 用闭合弧，其余走胶囊眼 */
const useArc = computed(() => props.mood === 'happy' || props.mood === 'sleeping')
const arcUp = computed(() => props.mood === 'happy')
</script>

<template>
  <svg class="face" :class="'is-' + mood" viewBox="0 0 100 100" aria-hidden="true">
    <defs>
      <!-- 屏幕：深蓝近黑，左上略亮。必须够深，眼睛的对比才拉得开 -->
      <radialGradient :id="gid + '-screen'" cx="50%" cy="38%" r="72%">
        <stop offset="0%" stop-color="#172f5c" />
        <stop offset="52%" stop-color="#0a1934" />
        <stop offset="100%" stop-color="#040a17" />
      </radialGradient>
      <!-- 屏幕高光：一颗偏左上的柔光，玻璃罩反光会再叠一层 -->
      <radialGradient :id="gid + '-sheen'" cx="34%" cy="26%" r="52%">
        <stop offset="0%" stop-color="#ffffff" stop-opacity=".20" />
        <stop offset="100%" stop-color="#ffffff" stop-opacity="0" />
      </radialGradient>
      <linearGradient :id="gid + '-eye'" x1="0" y1="0" x2="0" y2="1">
        <stop offset="0%" stop-color="#ffffff" />
        <stop offset="30%" stop-color="#c9fbff" />
        <stop offset="66%" stop-color="#6fe9ff" />
        <stop offset="100%" stop-color="#1fb9f5" />
      </linearGradient>
    </defs>

    <!-- 1. 面部屏 -->
    <ellipse class="screen" cx="50" cy="50" rx="25" ry="15.8" :fill="'url(#' + gid + '-screen)'" />
    <ellipse class="screen-sheen" cx="50" cy="50" rx="25" ry="15.8" :fill="'url(#' + gid + '-sheen)'" />

    <!-- 2. 倾听波纹：只在 listening 出现，从面部向外扩散 -->
    <g class="ripples">
      <ellipse class="ripple" cx="50" cy="50" rx="12.5" ry="9.8" />
      <ellipse class="ripple r2" cx="50" cy="50" rx="12.5" ry="9.8" />
    </g>

    <!-- 3. 胶囊眼 -->
    <g class="eyes-pill">
      <rect class="eye" x="38.6" y="41.2" width="6.8" height="17.6" rx="3.4" :fill="'url(#' + gid + '-eye)'" />
      <rect class="eye" x="54.6" y="41.2" width="6.8" height="17.6" rx="3.4" :fill="'url(#' + gid + '-eye)'" />
    </g>

    <!-- 4. 弧线眼：happy 上弯、sleeping 闭合 -->
    <g class="eyes-arc" :class="{ up: arcUp }">
      <path class="arc" d="M37 50.8 Q42 44.5 47 50.8" />
      <path class="arc" d="M53 50.8 Q58 44.5 63 50.8" />
    </g>

    <!-- 5. 加载环：loading 时套在一只眼外侧，替代"转圈"文字 -->
    <g class="loader">
      <circle class="loader-track" cx="50" cy="50" r="15.6" />
      <circle class="loader-arc" cx="50" cy="50" r="15.6" />
    </g>
  </svg>
</template>

<style scoped>
.face {
  width: 100%;
  height: 100%;
  display: block;
  overflow: visible;
}

/* ---------- 屏幕 ---------- */
.screen {
  /* 基准给 transparent 而不是留空：CSS 无法在 none→颜色 之间插值，
     留空的话 listening 进出时描边会硬切一下 */
  stroke: transparent;
  stroke-width: 1.7;
  transition: opacity .5s ease, stroke .4s ease, stroke-opacity .4s ease;
}
/* 休眠时整块屏暗下去，但不消失——灭掉会显得"组件坏了" */
.is-sleeping .screen { opacity: .55; }

.screen-sheen {
  transition: opacity .5s ease;
}
.is-sleeping .screen-sheen { opacity: .35; }

/* ---------- 胶囊眼 ---------- */
.eyes-pill {
  transform-origin: 50% 50%;
  transition: opacity .28s ease, transform .45s cubic-bezier(.34, 1.4, .5, 1);
}
.eye {
  /* 发光靠三层 drop-shadow：紧贴的一层勾边，两层往外散开 */
  filter: drop-shadow(0 0 2px rgba(160, 240, 255, 1))
          drop-shadow(0 0 7px rgba(90, 210, 255, .85))
          drop-shadow(0 0 16px rgba(56, 150, 255, .45));
  transform-origin: center;
  transition: transform .4s cubic-bezier(.34, 1.4, .5, 1), opacity .3s ease;
}

/* idle：缓慢眨眼 + 轻微呼吸亮度 */
.is-idle .eye { animation: blink 5.6s ease-in-out infinite, eyeBreath 4.2s ease-in-out infinite; }
.is-idle .eye + .eye { animation-delay: .04s, .3s; }

@keyframes blink {
  0%, 92%, 100% { transform: scaleY(1); }
  95%           { transform: scaleY(.08); }
  98%           { transform: scaleY(1); }
}
@keyframes eyeBreath {
  0%, 100% { opacity: .86; }
  50%      { opacity: 1; }
}

/* happy：胶囊眼淡出，交给弧线眼 */
.is-happy .eyes-pill { opacity: 0; }

/* thinking：眼睛收窄、整体上移，像在"看别处" */
.is-thinking .eyes-pill { transform: translate(1.4px, -2.2px); }
.is-thinking .eye { transform: scaleY(.66); opacity: .88; }

/* speaking：随节奏纵向伸缩。
   静态帧必须和 idle 分得开——只靠脉动动画的话，截图/降级动画时两者完全同形，
   所以这里把瞳色换成更白的高亮值并加强外发光，读起来是"正在出力发声" */
.is-speaking .eye {
  fill: #d9faff;
  animation: speakPulse .82s ease-in-out infinite;
  filter: drop-shadow(0 0 3px rgba(210, 250, 255, 1))
          drop-shadow(0 0 10px rgba(120, 225, 255, .95))
          drop-shadow(0 0 20px rgba(70, 170, 255, .6));
}
.is-speaking .eye + .eye { animation-delay: .16s; }
@keyframes speakPulse {
  0%, 100% { transform: scaleY(.9); }
  50%      { transform: scaleY(1.14); }
}

/* listening：眼睛略微睁大露出波纹空间，同时屏幕本身亮一圈边。
   波纹是扩散动画，静止帧可能正好落在低透明度相位；屏幕描边是恒定可见的，
   保证"在接收声音"这件事任何时刻都成立 */
.is-listening .eye { transform: scaleY(1.08); }
.is-listening .screen {
  stroke: #5fd4ff;
  stroke-opacity: .9;
  filter: drop-shadow(0 0 6px rgba(95, 212, 255, .7));
}

/* loading：胶囊眼隐去，让位给加载环 */
.is-loading .eyes-pill { opacity: 0; }

/* sleeping：胶囊眼隐去 */
.is-sleeping .eyes-pill { opacity: 0; }

/* error：眼睛收窄下垂，改用粉瞳色（靠 CSS fill 覆盖 SVG 渐变引用）。
   不要用 hue-rotate 转色——青色调 -24° 会直接变成绿色，看着像中毒 */
.is-error .eye {
  fill: #ffa9ba;
  transform: scaleY(.72) translateY(1.2px);
  filter: drop-shadow(0 0 3px rgba(255, 190, 200, .95))
          drop-shadow(0 0 11px rgba(255, 120, 145, .6));
}
.is-error .eye + .eye { transform: scaleY(.72) translateY(1.2px); }

/* ---------- 弧线眼 ---------- */
.eyes-arc {
  opacity: 0;
  transition: opacity .3s ease;
}
.arc {
  fill: none;
  stroke: #7fe8ff;
  stroke-width: 3.6;
  stroke-linecap: round;
  filter: drop-shadow(0 0 3px rgba(127, 232, 255, .95))
          drop-shadow(0 0 10px rgba(64, 190, 255, .55));
}
.is-happy .eyes-arc,
.is-sleeping .eyes-arc { opacity: 1; }

/* 完全闭眼（睡觉）：弧线翻向下、变细、变暗 */
.is-sleeping .eyes-arc { opacity: .72; }
.is-sleeping .arc {
  stroke: #4fb6e0;
  stroke-width: 2.9;
  transform: translateY(2px) scaleY(-.62);
  transform-origin: 50% 50%;
  filter: drop-shadow(0 0 2px rgba(90, 180, 220, .5));
}

/* 开心时弧线轻轻弹一下 */
.is-happy .eyes-arc { animation: arcPop .6s cubic-bezier(.34, 1.6, .5, 1); }
@keyframes arcPop {
  0%   { transform: scale(.86); }
  60%  { transform: scale(1.06); }
  100% { transform: scale(1); }
}

/* ---------- 倾听波纹 ---------- */
.ripples { opacity: 0; transition: opacity .3s ease; }
.is-listening .ripples { opacity: 1; }
.ripple {
  fill: none;
  stroke: #7fe2ff;
  stroke-width: 1.3;
  transform-origin: 50% 50%;
  animation: rippleOut 2.4s ease-out infinite;
}
.ripple.r2 { animation-delay: 1.2s; }
@keyframes rippleOut {
  /* 起点不给 0：两颗波纹交替 1.2s，一旦两头都落在 0 就会有几帧整块屏什么都没有 */
  0%   { transform: scale(.42); opacity: .18; }
  22%  { opacity: .62; }
  70%  { opacity: .28; }
  100% { transform: scale(1.45); opacity: 0; }
}

/* ---------- 加载环 ---------- */
.loader { opacity: 0; transition: opacity .3s ease; }
.is-loading .loader { opacity: 1; }
.loader-track {
  fill: none;
  stroke: rgba(127, 232, 255, .18);
  stroke-width: 1.6;
}
.loader-arc {
  fill: none;
  stroke: #7fe8ff;
  stroke-width: 1.8;
  stroke-linecap: round;
  stroke-dasharray: 24 62;
  transform-origin: 50% 50%;
  animation: loaderSpin 1.15s linear infinite;
  filter: drop-shadow(0 0 4px rgba(127, 232, 255, .8));
}
@keyframes loaderSpin {
  from { transform: rotate(0deg); }
  to   { transform: rotate(360deg); }
}

/* ---------- 降级 ---------- */
@media (prefers-reduced-motion: reduce) {
  .eye, .ripple, .loader-arc, .eyes-arc { animation: none !important; }
  .is-listening .ripples { opacity: .5; }
}
</style>
