<script setup>
/**
 * GlassIconButton — 统一玻璃图标按钮（2026-12-09 四改：CSS 液态玻璃圆底座）
 * ------------------------------------------------------------
 * 泡膜底座在小宿主上有 shader 固有瑕疵（内缘环 + 静态亮斑，小尺寸读作「内框」，
 * 用户多轮截图裁决不接受），故回退 space-light.css 第 18 节批准的 CSS 深色液态玻璃
 * 配方；泡膜仅保留在开关与滑杆 thumb 上（宿主足够大、膜缘读作泡膜质感）。
 * 圆 silhouette（999px）：与顶栏/侧栏圆形钮观感统一，无方角内框问题。
 * 渲染真实 <button>/<a>，保留事件、disabled、aria 与键盘焦点；图标走 slot，
 * 颜色由使用方 CSS color 控制；plain=true 关闭悬停抬升（滚动列表 / 抽屉内必须）。
 */

const props = defineProps({
  /** 图标按钮边长（正方形） */
  size: { type: Number, default: 38 },
  /** 保留参数（圆 silhouette 优先，不再生效于形状） */
  radius: { type: Number, default: 11 },
  /** 渲染为 <a>（传 href）或 <button> */
  href: { type: String, default: '' },
  target: { type: String, default: '' },
  ariaLabel: { type: String, default: '' },
  title: { type: String, default: '' },
  type: { type: String, default: 'button' },
  disabled: { type: Boolean, default: false },
  /** 选中态：加 on 类，高亮由使用方覆盖 */
  on: { type: Boolean, default: false },
  /** true 关闭悬停抬升（性能/观感降级位） */
  plain: { type: Boolean, default: false },
});
defineEmits(['click']);
</script>

<template>
  <a
    v-if="href"
    class="gl-ib-wrap"
    :class="{ on, plain }"
    :href="href"
    :target="target || undefined"
    :rel="target === '_blank' ? 'noreferrer' : undefined"
    :aria-label="ariaLabel || title"
    :title="title || undefined"
    :style="{ width: size + 'px', height: size + 'px' }"
    @click="$emit('click', $event)"
  ><span class="gl-ib__ico"><slot /></span></a>
  <button
    v-else
    class="gl-ib-wrap"
    :class="{ on, plain }"
    :type="type"
    :disabled="disabled"
    :aria-label="ariaLabel || title"
    :title="title || undefined"
    :style="{ width: size + 'px', height: size + 'px' }"
    @click="$emit('click', $event)"
  ><span class="gl-ib__ico"><slot /></span></button>
</template>

<style scoped>
/* space-light.css 第 18 节批准配方（圆 silhouette） */
.gl-ib-wrap {
  display: grid;
  place-items: center;
  flex: none;
  padding: 0;
  border: 1px solid rgba(255, 255, 255, 0.16);
  border-radius: 999px;
  background: linear-gradient(180deg, rgba(255, 255, 255, 0.14), rgba(255, 255, 255, 0.05));
  box-shadow:
    inset 0 1px 1px rgba(255, 255, 255, 0.18),
    inset 0 -1px 1px rgba(0, 0, 0, 0.16),
    0 8px 20px -10px rgba(0, 0, 0, 0.5);
  -webkit-backdrop-filter: blur(6px) saturate(1.4);
  backdrop-filter: blur(6px) saturate(1.4);
  color: rgba(226, 236, 250, 0.82);
  cursor: pointer;
  outline: none;
  -webkit-tap-highlight-color: transparent;
  transition:
    transform 160ms ease,
    background 160ms ease,
    border-color 160ms ease,
    color 160ms ease;
}
.gl-ib-wrap:hover:not(.plain):not(:disabled) {
  background: linear-gradient(180deg, rgba(255, 255, 255, 0.24), rgba(255, 255, 255, 0.1));
  border-color: rgba(255, 255, 255, 0.3);
  color: #ffffff;
  transform: translateY(-1px);
}
.gl-ib-wrap:active:not(:disabled) { transform: scale(0.97); }
.gl-ib-wrap:disabled { cursor: default; opacity: 0.55; }
.gl-ib-wrap:focus-visible {
  outline: 2px solid rgba(147, 197, 253, 0.55);
  outline-offset: 2px;
}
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
</style>
