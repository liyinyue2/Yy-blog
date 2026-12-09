<script setup>
/**
 * GlassIconButton — 统一玻璃图标按钮
 * ------------------------------------------------------------
 * 基于 Vue Bits GlassSurface（MIT，源码级集成），封装规范第六节要求的
 * "统一的玻璃按钮组件"。图标/按钮/导航/Dock 等小交互件全部走这里，
 * 不允许各区域重复手写玻璃样式。
 *
 * 设计决策（2026-12-08 二次改版：官方默认参数）：
 *  - 全部玻璃表现交给官方 GlassSurface 默认值：refraction=true（Chromium SVG
 *    折射）、distortionScale=-180、borderWidth=0.07、blur=11、opacity=0.93、
 *    brightness=50、红绿蓝色散 0/10/20（边缘出彩虹光，官方质感的一部分）。
 *  - backgroundOpacity=0：无白霜，背景雪夜清晰透过。
 *  - 内部渲染真实 <button>/<a>，保留事件、disabled、aria 与键盘焦点。
 *  - 图标走 slot（原样传 SVG），颜色由使用方通过 CSS color 控制，
 *    深色雪夜上默认亮白，业务色由外部 class 覆盖。
 */
import GlassSurface from '../vue-bits/GlassSurface.vue'

const props = defineProps({
  /** 图标按钮边长（正方形） */
  size: { type: Number, default: 38 },
  radius: { type: Number, default: 11 },
  /** 渲染为 <a>（传 href）或 <button> */
  href: { type: String, default: '' },
  target: { type: String, default: '' },
  ariaLabel: { type: String, default: '' },
  title: { type: String, default: '' },
  type: { type: String, default: 'button' },
  disabled: { type: Boolean, default: false },
  /** 选中态：加 on 类，高亮由 glass-tokens 变量控制 */
  on: { type: Boolean, default: false },
  /**
   * 性能降级：true 时关掉官方 SVG 折射（走毛玻璃路径）。
   * 用于随页面滚动的小图标——折射在 Chromium 是软件光栅化，
   * 滚动时每帧重算（顶栏并非 sticky，会随内容滚走）。
   * 固定门面件（侧栏/Dock）保持 false 用完整折射。
   */
  plain: { type: Boolean, default: false },
})
defineEmits(['click'])
</script>

<template>
  <GlassSurface
    class="gl-ib-wrap"
    :class="{ on }"
    :width="size"
    :height="size"
    :border-radius="radius"
    :refraction="!plain"
  >
    <a
      v-if="href"
      class="gl-ib"
      :href="href"
      :target="target || undefined"
      :rel="target === '_blank' ? 'noreferrer' : undefined"
      :aria-label="ariaLabel || title"
      :title="title || undefined"
      @click="$emit('click', $event)"
    ><span class="gl-ib__ico"><slot /></span></a>
    <button
      v-else
      class="gl-ib"
      :type="type"
      :disabled="disabled"
      :aria-label="ariaLabel || title"
      :title="title || undefined"
      @click="$emit('click', $event)"
    ><span class="gl-ib__ico"><slot /></span></button>
  </GlassSurface>
</template>

<style scoped>
/* GlassSurface 实例只当底座；内部 .gl-ib 铺满并承接交互态 */
.gl-ib-wrap { display: block; flex: none; }
.gl-ib-wrap :deep(.glass-surface__content) { padding: 0; }
/* 2026-12-08 玻璃感回归：恢复官方 fallback 毛玻璃（blur 12px），
   提合成层让滚动时 GPU 缓存采样。
   GlassSurface 根元素同时挂两个类（同一元素），:deep() 后代选择器匹配不到 */
.gl-ib-wrap.glass-surface--fallback {
  will-change: backdrop-filter;
}

.gl-ib {
  width: 100%;
  height: 100%;
  display: grid;
  place-items: center;
  padding: 0;
  border: 0 !important;
  border-radius: inherit;
  background: none !important;
  background-image: none !important;
  box-shadow: none !important;
  -webkit-backdrop-filter: none !important;
  backdrop-filter: none !important;
  color: var(--gl-ink, #f2f6ff);
  font: inherit;
  cursor: pointer;
  outline: none;
  -webkit-tap-highlight-color: transparent;
  transition:
    transform var(--gl-t-fast, 160ms) var(--gl-ease, ease),
    color var(--gl-t-fast, 160ms) var(--gl-ease, ease);
}
.gl-ib:disabled { cursor: default; opacity: 0.55; }

.gl-ib__ico {
  display: grid;
  place-items: center;
  width: 55%;
  height: 55%;
  pointer-events: none;
}
.gl-ib__ico :deep(svg) {
  width: 100%;
  height: 100%;
  fill: none;
  stroke: currentColor;
  stroke-width: 1.7;
  stroke-linecap: round;
  stroke-linejoin: round;
}

/* 悬停：整座玻璃上浮 + 提亮（底座态写在 wrap 上，:hover 联动） */
.gl-ib-wrap { transition: transform var(--gl-t-fast, 160ms) var(--gl-ease, ease); }
.gl-ib-wrap:hover { transform: translateY(var(--gl-lift, -2px)); }
.gl-ib-wrap:hover .gl-ib { color: #ffffff; }
.gl-ib-wrap:active .gl-ib { transform: scale(var(--gl-press-scale, 0.965)); }
.gl-ib:focus-visible {
  outline: 2px solid rgba(122, 162, 255, 0.7);
  outline-offset: -2px;
  border-radius: inherit;
}

/* 选中态：亮玻璃顶格 + 强调墨色 */
.gl-ib-wrap.on {
  background: var(--gl-tint-on, rgba(255, 255, 255, 0.92)) !important;
}
.gl-ib-wrap.on .gl-ib { color: #1c2434; }
</style>
