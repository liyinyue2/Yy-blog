<script setup>
/**
 * SoapBubbleMenu — 源 system.tsx:699 的简化 Vue 移植（2026-12-09 三改：回 CSS 液态玻璃）。
 * 偏差记录：源用双引擎形态 morph（trigger 膜拉伸成 panel、echo、内容反缩放、
 * focus 弹簧，~280 行）；本移植不做 morph。泡膜 shader 的内缘环在矩形/圆角宿主上
 * 读作"内框"，故 trigger 与 panel 底座改用 space-light.css 第 18 节批准的深色
 * 液态玻璃配方（CSS）；组件以受控 open 供弹层/菜单复用。
 */
const props = defineProps({
  open: { type: Boolean, default: false },
  align: { type: String, default: 'start' },
  material: { type: Object, default: () => ({}) },
});
const emit = defineEmits(['update:open']);
</script>

<template>
  <div class="soap-bubble-menu" :data-align="align" :data-open="open ? '' : undefined">
    <button
      v-if="$slots.trigger"
      type="button"
      class="soap-bubble-menu-trigger"
      @click="emit('update:open', !open)"
    ><slot name="trigger"></slot></button>
    <Transition name="soap-menu-panel">
      <div v-if="open" class="soap-bubble-menu-panel">
        <div class="soap-bubble-menu-body">
          <slot name="panel"></slot>
        </div>
      </div>
    </Transition>
  </div>
</template>

<style scoped>
/* 深色液态玻璃配方：与 space-light.css 第 18 节 .g-btn 同参（2026-12-08 批准） */
.soap-bubble-menu { position: relative; display: inline-block; }
.soap-bubble-menu-trigger {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 6px;
  height: 34px;
  padding: 0 14px;
  border-radius: 9999px;
  background: linear-gradient(180deg, rgba(255, 255, 255, 0.14), rgba(255, 255, 255, 0.05));
  border: 1px solid rgba(255, 255, 255, 0.16);
  box-shadow:
    inset 0 1px 1px rgba(255, 255, 255, 0.18),
    inset 0 -1px 1px rgba(0, 0, 0, 0.16),
    0 8px 20px -10px rgba(0, 0, 0, 0.5);
  -webkit-backdrop-filter: blur(6px) saturate(1.4);
  backdrop-filter: blur(6px) saturate(1.4);
  color: rgba(226, 236, 250, 0.82);
  font: inherit;
  font-size: 12px;
  cursor: pointer;
}
.soap-bubble-menu-panel {
  position: absolute;
  top: calc(100% + 8px);
  left: 0;
  z-index: 60;
  min-width: 180px;
  max-height: 60vh;
  overflow: auto;
  border-radius: 20px;
  background: linear-gradient(180deg, rgba(255, 255, 255, 0.14), rgba(255, 255, 255, 0.05));
  border: 1px solid rgba(255, 255, 255, 0.16);
  box-shadow:
    inset 0 1px 1px rgba(255, 255, 255, 0.18),
    inset 0 -1px 1px rgba(0, 0, 0, 0.16),
    0 18px 40px -18px rgba(0, 0, 0, 0.6);
  -webkit-backdrop-filter: blur(6px) saturate(1.4);
  backdrop-filter: blur(6px) saturate(1.4);
}
.soap-bubble-menu[data-align='end'] .soap-bubble-menu-panel { left: auto; right: 0; }
.soap-bubble-menu-body { padding: 8px; }
.soap-menu-panel-enter-active,
.soap-menu-panel-leave-active { transition: opacity 0.16s ease, transform 0.16s ease; }
.soap-menu-panel-enter-from,
.soap-menu-panel-leave-to { opacity: 0; transform: scale(0.96) translateY(-4px); }
</style>
