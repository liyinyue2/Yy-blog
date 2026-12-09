<script setup>
/**
 * GlassNavigationItem — 侧栏玻璃导航项
 * ------------------------------------------------------------
 * 基于 Vue Bits GlassSurface 官方组件（默认折射参数）+ 真实 <button>，
 * 保留 SpaceShell 的 active/dispatch 事件模型。
 * 2026-12-08：参数全部交回官方默认（distortionScale=-180、blur=11、
 * 色散 0/10/20），深色雪夜里边缘折射真实可见；选中态用"亮玻璃胶囊"。
 *
 * 规范要求：不要普通纯色方形背景 → 底座始终是玻璃；
 * 选中高亮明显但克制 → 提亮 + 描边，不做大面积彩色。
 */
import GlassSurface from '../vue-bits/GlassSurface.vue'

const props = defineProps({
  label: { type: String, required: true },
  icon: { type: String, default: '' },   /* SVG path d，走 currentColor */
  on: { type: Boolean, default: false },
  badge: { type: [String, Number], default: '' },
})
const emit = defineEmits(['select'])
</script>

<template>
  <GlassSurface
    class="gl-nav-wrap"
    :class="{ on }"
    width="100%"
    :height="44"
    :border-radius="13"
  >
    <button type="button" class="gl-nav" :aria-label="label" :aria-current="on ? 'page' : undefined"
            @click="emit('select', $event)">
      <span class="gl-nav__ico" aria-hidden="true">
        <svg viewBox="0 0 24 24"><path :d="icon" /></svg>
      </span>
      <span class="gl-nav__label">{{ label }}</span>
      <em v-if="badge !== '' && badge !== 0" class="gl-nav__badge">{{ badge > 99 ? '99+' : badge }}</em>
    </button>
  </GlassSurface>
</template>

<style scoped>
.gl-nav-wrap { display: block; width: 100%; }
.gl-nav-wrap :deep(.glass-surface__content) { padding: 0; }

.gl-nav {
  width: 100%;
  height: 100%;
  display: flex;
  align-items: center;
  gap: 11px;
  padding: 0 13px;
  border: 0 !important;
  border-radius: inherit;
  background: none !important;
  box-shadow: none !important;
  -webkit-backdrop-filter: none !important;
  backdrop-filter: none !important;
  color: var(--gl-ink-soft, rgba(226, 236, 250, 0.72));
  font: inherit;
  font-size: 13.5px;
  font-weight: 500;
  cursor: pointer;
  outline: none;
  transition: color var(--gl-t-fast, 160ms) var(--gl-ease, ease);
}
.gl-nav:focus-visible {
  outline: 2px solid rgba(122, 162, 255, 0.7);
  outline-offset: -2px;
}

.gl-nav__ico {
  display: grid;
  place-items: center;
  width: 20px;
  height: 20px;
  flex: none;
}
.gl-nav__ico svg {
  width: 100%;
  height: 100%;
  fill: none;
  stroke: currentColor;
  stroke-width: 1.7;
  stroke-linecap: round;
  stroke-linejoin: round;
}
.gl-nav__label { flex: 1; min-width: 0; text-align: left; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }

.gl-nav__badge {
  font-style: normal;
  font-size: 10.5px;
  font-weight: 600;
  line-height: 1;
  padding: 4px 6px;
  border-radius: 99px;
  background: rgba(58, 65, 80, 0.10);
  color: inherit;
  flex: none;
}

/* Hover：光泽提亮（由父级 wrap 响应） */
.gl-nav-wrap { transition: transform var(--gl-t-fast, 160ms) var(--gl-ease, ease); }
.gl-nav-wrap:hover { transform: translateY(-1px); }
.gl-nav-wrap:hover :global(.gl-nav) { color: #ffffff; }

/* 选中：亮玻璃顶格 + 描边 + 深墨 */
.gl-nav-wrap.on {
  background: var(--gl-tint-on, rgba(255, 255, 255, 0.92)) !important;
  box-shadow:
    inset 0 1px 0 var(--gl-hl-top, rgba(255, 255, 255, 0.92)),
    0 6px 18px -10px rgba(0, 0, 0, 0.5),
    0 0 0 1px var(--gl-rim-strong, rgba(255, 255, 255, 0.95)) !important;
}
.gl-nav-wrap.on .gl-nav { color: #1c2434; font-weight: 600; }
.gl-nav-wrap.on .gl-nav__badge { background: #1c2434; color: #fff; }
</style>
