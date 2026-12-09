<script setup>
/**
 * GlassCard — Vue Bits GlassSurface 官方组件卡片封装
 *
 * 2026-12-08 用户验收裁决：恢复 refraction=true（液态玻璃 SVG 折射）。
 * 用户反馈 fallback 毛玻璃"没变化"，指定要 vue-bits 演示的液态玻璃观感
 * （雪夜雪花在卡片背后弯折的位移感）。性能代价已知：SVG 折射在 Chromium
 * 走软件光栅化，滚动区内曾实测占帧时长 ~27%；如再现卡顿，按
 * space-light.css 第 5 节注释回退 refraction=false。
 * backgroundOpacity 0.1 + color-scheme: dark 的黑霜路径保留（文字可读），
 * red/green/blue-offset 归零防彩虹星芒的策略保留。
 */
import GlassSurface from './GlassSurface.vue'

defineProps({
  radius: { type: Number, default: 20 },
})
</script>

<template>
  <div class="gs-card">
    <GlassSurface
      width="100%"
      height="100%"
      :border-radius="radius"
      :background-opacity="0.1"
      :refraction="true"
      :red-offset="0"
      :green-offset="0"
      :blue-offset="0"
      class="gs-card__surface"
    >
      <div class="gs-card__body"><slot /></div>
    </GlassSurface>
  </div>
</template>

<style scoped>
.gs-card { position: relative; min-width: 0; }
.gs-card__surface { width: 100%; height: 100%; }
.gs-card__body {
  width: 100%;
  box-sizing: border-box;
  padding: 18px 20px;
  text-align: left;
  display: block;
}
/* 组件内层自带 0.5rem 内边距，与 body 的内边距叠加会让卡片变胖，归零 */
.gs-card__surface :deep(.glass-surface__content) { padding: 0; }
/* 2026-12-08 玻璃感回归：恢复官方 fallback 毛玻璃（blur 12px saturate 1.4）。
   用户反馈上一轮性能优化把滚动区玻璃感全去掉了。性能上不再裸奔——
   下面给卡片提升为合成层，滚动时 GPU 只需对背景做一次缓存采样，
   不再每帧走软件重算；若实测仍卡，回退方式见 space-light.css 第 5 节注释。
   注意：GlassSurface 根元素同时挂 .gs-card__surface 和 .glass-surface--fallback
   两个类（同一元素），:deep() 后代选择器匹配不到，必须用复合选择器。 */
.gs-card__surface.glass-surface--fallback {
  will-change: backdrop-filter;
}
</style>
