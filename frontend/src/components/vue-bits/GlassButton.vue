<script setup>
/**
 * GlassButton — Vue Bits GlassSurface 官方组件按钮封装
 * ------------------------------------------------------------
 * 2026-12-08 改版：参数与外观全部交给官方组件默认值，
 * 不再手调 brightness/saturation/offset，也不再叠加白磨砂 CSS。
 * 采用官方用法示例的一组推荐值：
 *   :distortion-scale="-180"  边缘折射强度（官方默认）
 *   :displace="0.5"           轻微磨砂（官方示例）
 *   :background-opacity="0.1" 官方示例的薄霜面
 * 其余（refraction / borderWidth / blur / opacity / brightness /
 * saturation / 红绿蓝色散 0/10/20）全部走组件官方默认。
 * 内部仍渲染原生 <button>，保留事件、disabled、aria 语义。
 */
import GlassSurface from './GlassSurface.vue'

defineProps({
  width: { type: [Number, String], default: '100%' },
  height: { type: [Number, String], default: 36 },
  radius: { type: Number, default: 20 },
  type: { type: String, default: 'button' },
  disabled: { type: Boolean, default: false },
  /**
   * 性能降级：true 时关掉官方 SVG 折射（走毛玻璃 fallback 路径）。
   * 用于随页面滚动的小按钮——折射在 Chromium 是软件光栅化，
   * 滚动时每帧重算。固定门面件不传。
   */
  plain: { type: Boolean, default: false },
})
defineEmits(['click'])
</script>

<template>
  <GlassSurface
    :width="width"
    :height="height"
    :border-radius="radius"
    :distortion-scale="-180"
    :displace="0.5"
    :background-opacity="0.1"
    :refraction="!plain"
    class="gs-btn-wrap"
  >
    <button
      :type="type"
      class="gs-btn"
      :disabled="disabled"
      @click="$emit('click', $event)"
    ><slot /></button>
  </GlassSurface>
</template>

<style scoped>
/* flex 容器内默认 flex-shrink:1 会把 width="100%" 的按钮压扁，
   这里禁用收缩，宽度完全由 width 属性决定 */
.gs-btn-wrap { display: block; flex: none; }
/* 内部按钮只负责命中与语义，外观全部交给 GlassSurface 的折射：
   清空业务皮肤层（space-light.css 第 18 节 .g-btn 配方）可能
   溢进来的背景/边框/阴影/滤镜，避免两层玻璃叠加变浑浊。 */
.gs-btn {
  width: 100%;
  height: 100%;
  min-height: 0;
  padding: 0 12px;
  border: 0 !important;
  border-radius: inherit;
  background: none !important;
  background-image: none !important;
  box-shadow: none !important;
  -webkit-backdrop-filter: none !important;
  backdrop-filter: none !important;
  color: inherit;
  font: inherit;
  font-size: 12px;
  line-height: 1;
  cursor: pointer;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 6px;
  white-space: nowrap;
  transform: none !important;
}
.gs-btn:disabled { cursor: default; opacity: 0.6; }
/* 组件内层自带 0.5rem 内边距，会把按钮高度吃成 (高度-16)，
   归零后按钮才能撑满整个玻璃尺寸 */
.gs-btn-wrap :deep(.glass-surface__content) { padding: 0; }
/* 2026-12-08 玻璃感回归：恢复官方 fallback 毛玻璃（blur 12px）。
   按钮数量可控，小面积 blur 代价有限；提合成层让滚动时 GPU 缓存采样。
   GlassSurface 根元素同时挂两个类（同一元素），:deep() 后代选择器匹配不到 */
.gs-btn-wrap.glass-surface--fallback {
  will-change: backdrop-filter;
}
</style>
