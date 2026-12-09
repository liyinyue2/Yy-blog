<script setup>
/**
 * GlassShortcut — 快捷启动玻璃瓷砖
 * ------------------------------------------------------------
 * 基于 Vue Bits GlassSurface 官方组件（默认折射参数）。
 * 2026-12-08：参数交回官方默认（distortionScale=-180、blur=11、
 * 色散 0/10/20），深色雪夜上边缘出自然色散光；每个瓷砖保留原有
 * <a target=_blank> 链接与品牌色。
 *
 * 规范要求：保留品牌识别色（图标 stroke 用内联 color）、
 * hover 轻微 3D 倾斜 + 浮起 + 高光。
 */
import GlassSurface from '../vue-bits/GlassSurface.vue'

defineProps({
  label: { type: String, required: true },
  href: { type: String, required: true },
  /** 图标 SVG 字符串（QUICK_SITES.icon 原样） */
  icon: { type: String, required: '' },
  /**
   * 性能降级：true 时关掉官方 SVG 折射（走毛玻璃 fallback 路径）。
   * 用于随页面滚动的小瓷砖——折射在 Chromium 是软件光栅化，
   * 滚动时每帧重算。固定门面件不传。
   */
  plain: { type: Boolean, default: false },
})
</script>

<template>
  <a :href="href" target="_blank" rel="noopener" class="gl-sc" :title="label">
    <GlassSurface
      class="gl-sc__tile"
      :width="46"
      :height="46"
      :border-radius="15"
      :refraction="!plain"
    >
      <span class="gl-sc__ico" v-html="icon"></span>
    </GlassSurface>
    <em class="gl-sc__label">{{ label }}</em>
  </a>
</template>

<style scoped>
.gl-sc {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 5px;
  text-decoration: none;
  -webkit-tap-highlight-color: transparent;
  /* 3D 倾斜的透视容器 */
  perspective: 300px;
}

.gl-sc__tile {
  transition:
    transform var(--gl-t-slow, 320ms) var(--gl-ease, ease),
    box-shadow var(--gl-t-slow, 320ms) var(--gl-ease, ease);
  transform-style: preserve-3d;
}
.gl-sc__tile :deep(.glass-surface__content) { padding: 0; }
/* 2026-12-08 玻璃感回归：恢复官方 fallback 毛玻璃（blur 12px），
   提合成层让滚动时 GPU 缓存采样。
   GlassSurface 根元素同时挂两个类（同一元素），:deep() 后代选择器匹配不到 */
.gl-sc__tile.glass-surface--fallback {
  will-change: backdrop-filter;
}

.gl-sc__ico {
  display: grid;
  place-items: center;
  width: 100%;
  height: 100%;
}
.gl-sc__ico :deep(svg) {
  width: 50%;
  height: 50%;
  fill: none;
  stroke: currentColor;
  stroke-width: 1.8;
  stroke-linecap: round;
  stroke-linejoin: round;
}

.gl-sc__label {
  font-style: normal;
  font-size: 10.5px;
  color: var(--gl-ink-soft, rgba(226, 236, 250, 0.72));
  font-weight: 500;
  max-width: 100%;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  transition: color var(--gl-t-fast, 160ms) var(--gl-ease, ease);
}

/* Hover：轻微 3D 倾斜 + 浮起 + 高光（玻璃底座自身提亮） */
.gl-sc:hover .gl-sc__tile {
  transform: translateY(-4px) rotateX(8deg) rotateY(-8deg);
  box-shadow:
    inset 0 1px 0 var(--gl-hl-top, rgba(255, 255, 255, 0.92)),
    0 14px 30px -14px rgba(0, 0, 0, 0.55) !important;
}
.gl-sc:hover .gl-sc__label { color: #ffffff; }
.gl-sc:active .gl-sc__tile { transform: translateY(-1px) scale(0.96); }
.gl-sc:focus-visible { outline: 2px solid rgba(122, 162, 255, 0.7); outline-offset: 3px; border-radius: 8px; }

@media (prefers-reduced-motion: reduce) {
  .gl-sc:hover .gl-sc__tile { transform: none; }
  .gl-sc__tile { transition: none; }
}
</style>
