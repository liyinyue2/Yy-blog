<script setup>
/**
 * GlassButton — 统一按钮组件（2026-12-09 四改：pill 回 CSS 液态玻璃）
 * ------------------------------------------------------------
 * 泡膜（soap-bubble）在 pill/矩形宿主上会画出 shader 固有的内缘环，读作"内框"，
 * 且材质 thickness/filmScale 归零被 renderer 的 tuning clamp 拦截（像素零变化），
 * 故 pill 底座回退到 space-light.css 第 18 节批准的深色液态玻璃配方（CSS 实现）。
 * 泡膜保留在圆形图标钮（GlassIconButton）、开关与滑杆 thumb 上——圆 silhouette 下
 * 膜内缘贴合泡泡边，读作泡膜 rim。内部仍渲染原生 <button>，保留事件、disabled、
 * aria 语义与 .gs-btn 业务皮肤层；plain 仅去掉 hover 抬升（性能降级位）。
 */
const props = defineProps({
  width: { type: [Number, String], default: '100%' },
  height: { type: [Number, String], default: 36 },
  radius: { type: Number, default: 20 },
  type: { type: String, default: 'button' },
  disabled: { type: Boolean, default: false },
  /** 性能降级：true 时去掉 hover 抬升与 backdrop 模糊的过渡开销位。 */
  plain: { type: Boolean, default: false },
});
defineEmits(['click']);

const px = (value) => (typeof value === 'number' ? value + 'px' : value);
const hostStyle = computed(() => ({
  width: px(props.width),
  height: px(props.height),
  borderRadius: px(props.radius),
}));
import { computed } from 'vue';
</script>

<template>
  <div class="gs-btn-wrap" :class="{ 'is-plain': plain }" :style="hostStyle">
    <button
      :type="type"
      class="gs-btn"
      :disabled="disabled"
      @click="$emit('click', $event)"
    ><slot /></button>
  </div>
</template>

<style scoped>
/* flex 容器内默认 flex-shrink:1 会把 width="100%" 的按钮压扁，
   这里禁用收缩，宽度完全由 width 属性决定 */
.gs-btn-wrap { display: block; flex: none; }
/* 深色液态玻璃配方：与 space-light.css 第 18 节 .g-btn 同参（2026-12-08 批准） */
.gs-btn-wrap {
  background: linear-gradient(180deg, rgba(255, 255, 255, 0.14), rgba(255, 255, 255, 0.05));
  border: 1px solid rgba(255, 255, 255, 0.16);
  box-shadow:
    inset 0 1px 1px rgba(255, 255, 255, 0.18),
    inset 0 -1px 1px rgba(0, 0, 0, 0.16),
    0 8px 20px -10px rgba(0, 0, 0, 0.5);
  -webkit-backdrop-filter: blur(6px) saturate(1.4);
  backdrop-filter: blur(6px) saturate(1.4);
  transition: background 0.25s ease, box-shadow 0.25s ease, transform 0.25s cubic-bezier(0.34, 1.56, 0.64, 1);
}
.gs-btn-wrap:hover {
  background: linear-gradient(180deg, rgba(255, 255, 255, 0.24), rgba(255, 255, 255, 0.10));
  border-color: rgba(255, 255, 255, 0.30);
  box-shadow:
    inset 0 1px 1px rgba(255, 255, 255, 0.26),
    inset 0 -1px 1px rgba(0, 0, 0, 0.12),
    0 12px 26px -12px rgba(0, 0, 0, 0.55);
  transform: translateY(-1px);
}
.gs-btn-wrap:active { transform: translateY(0) scale(0.97); }
.gs-btn-wrap.is-plain:hover { transform: none; }
/* 内部按钮只负责命中与语义，外观交给宿主层 */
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
  color: rgba(226, 236, 250, 0.82);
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
  position: relative;
  z-index: 1;
}
.gs-btn:disabled { cursor: default; opacity: 0.6; }
</style>
