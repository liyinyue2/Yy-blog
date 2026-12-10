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

const props = defineProps({
  label: { type: String, required: true },
  icon: { type: String, default: '' },   /* SVG path d，走 currentColor */
  on: { type: Boolean, default: false },
  badge: { type: [String, Number], default: '' },
})
const emit = defineEmits(['select'])
</script>

<template>
  <button type="button" class="gl-nav" :class="{ on }" :aria-label="label" :aria-current="on ? 'page' : undefined"
          @click="emit('select', $event)">
      <span class="gl-nav__ico" aria-hidden="true">
        <svg viewBox="0 0 24 24"><path :d="icon" /></svg>
      </span>
      <span class="gl-nav__label">{{ label }}</span>
      <em v-if="badge !== '' && badge !== 0" class="gl-nav__badge">{{ badge > 99 ? '99+' : badge }}</em>
  </button>
</template>

<style scoped>

.gl-nav {
  width: 100%;
  min-height: 46px;
  display: flex;
  align-items: center;
  gap: 11px;
  padding: 6px 12px;
  border: 1px solid rgba(255, 255, 255, 0.17);
  border-radius: 15px;
  background: linear-gradient(180deg, rgba(255, 255, 255, 0.18) 0%, rgba(255, 255, 255, 0.07) 55%, rgba(10, 14, 22, 0.10) 100%);
  box-shadow:
    inset 0 1px 0 rgba(255, 255, 255, 0.26),
    inset 0 -1px 0 rgba(0, 0, 0, 0.30),
    0 10px 22px -12px rgba(0, 0, 0, 0.60);
  -webkit-backdrop-filter: blur(6px) saturate(1.4);
  backdrop-filter: blur(6px) saturate(1.4);
  color: var(--gl-ink-soft, rgba(226, 236, 250, 0.72));
  font: inherit;
  font-size: 14px;
  font-weight: 500;
  cursor: pointer;
  outline: none;
  transition: color var(--gl-t-fast, 160ms) var(--gl-ease, ease), background var(--gl-t-fast, 160ms) var(--gl-ease, ease), border-color var(--gl-t-fast, 160ms) var(--gl-ease, ease), transform var(--gl-t-fast, 160ms) var(--gl-ease, ease);
}
.gl-nav:focus-visible {
  outline: 2px solid rgba(122, 162, 255, 0.7);
  outline-offset: -2px;
}

.gl-nav__ico {
  display: grid;
  place-items: center;
  width: 28px;
  height: 28px;
  flex: none;
  border-radius: 9px;
  background: linear-gradient(180deg, rgba(255, 255, 255, 0.16), rgba(255, 255, 255, 0.05));
  border: 1px solid rgba(255, 255, 255, 0.10);
  box-shadow: inset 0 1px 0 rgba(255, 255, 255, 0.20);
}
.gl-nav__ico svg {
  width: 15px;
  height: 15px;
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
  font-weight: 700;
  line-height: 1;
  padding: 4px 7px;
  border-radius: 99px;
  background: rgba(255, 255, 255, 0.14);
  box-shadow: inset 0 1px 0 rgba(255, 255, 255, 0.18);
  color: rgba(232, 238, 252, 0.9);
  flex: none;
}

/* Hover：光泽提亮（2026-12-09 起按钮本体响应，不再经 wrap） */
.gl-nav:hover:not(.on) { transform: translateY(-1px); color: #ffffff; background: linear-gradient(180deg, rgba(255, 255, 255, 0.28) 0%, rgba(255, 255, 255, 0.12) 55%, rgba(10, 14, 22, 0.06) 100%); border-color: rgba(255, 255, 255, 0.32); }
.gl-nav:hover:not(.on) .gl-nav__ico { background: linear-gradient(180deg, rgba(255, 255, 255, 0.26), rgba(255, 255, 255, 0.10)); }

/* 选中：亮玻璃顶格 + 描边 + 深墨 */
.gl-nav.on {
  background: var(--gl-tint-on, rgba(255, 255, 255, 0.92)) !important;
  border-color: transparent;
  box-shadow:
    inset 0 1px 0 var(--gl-hl-top, rgba(255, 255, 255, 0.92)),
    inset 0 -1px 0 rgba(28, 36, 52, 0.18),
    0 12px 26px -14px rgba(0, 0, 0, 0.55),
    0 0 0 1px var(--gl-rim-strong, rgba(255, 255, 255, 0.95)) !important;
  color: #1c2434;
  font-weight: 600;
}
.gl-nav.on .gl-nav__ico { background: rgba(28, 36, 52, 0.10); border-color: rgba(28, 36, 52, 0.14); box-shadow: inset 0 1px 0 rgba(28, 36, 52, 0.10); }
.gl-nav.on .gl-nav__badge { background: #1c2434; color: #fff; box-shadow: none; }
</style>
