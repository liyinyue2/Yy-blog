<script setup>
/**
 * SoapBubbleSearch — 源 system.tsx:639 的 Vue 移植（2026-12-09 三改：pill 回 CSS 液态玻璃）。
 * 泡膜 shader 在 pill 宿主上的内缘环读作"内框"，且材质归零被 renderer tuning
 * clamp 拦截（像素零变化），故搜索字段底座改用 space-light.css 第 18 节批准的
 * 深色液态玻璃配方（CSS）。放大镜图标与源同参（circle 10.5/10.5 r6.5 + m15.5 15.5 5 5）。
 * 泡膜保留在圆形图标钮 / 开关 / 滑杆 thumb 上。
 */
import '../soap-bubble.css';

const props = defineProps({
  modelValue: { type: String, default: '' },
  placeholder: { type: String, default: '' },
  ariaLabel: { type: String, default: 'Search' },
  material: { type: Object, default: () => ({}) },
});
const emit = defineEmits(['update:modelValue', 'search']);
const onInput = (event) => emit('update:modelValue', event.target.value);
const onKeydown = (event) => {
  if (event.key === 'Enter') emit('search');
};
</script>

<template>
  <div class="soap-bubble-search">
    <svg
      class="soap-bubble-search-icon"
      viewBox="0 0 24 24"
      width="20"
      height="20"
      aria-hidden="true"
      fill="none"
      stroke="currentColor"
      stroke-width="1.8"
      stroke-linecap="round"
    >
      <circle cx="10.5" cy="10.5" r="6.5"></circle>
      <path d="m15.5 15.5 5 5"></path>
    </svg>
    <input
      type="search"
      class="soap-bubble-search-input"
      :value="modelValue"
      :placeholder="placeholder"
      :aria-label="ariaLabel"
      @input="onInput"
      @keydown="onKeydown"
    />
  </div>
</template>

<style scoped>
/* 深色液态玻璃配方：与 space-light.css 第 18 节 .g-btn 同参（2026-12-08 批准） */
.soap-bubble-search {
  display: flex;
  align-items: center;
  gap: 8px;
  width: 100%;
  min-width: 0;
  height: 40px;
  padding: 0 16px;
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
  transition: background 0.25s ease, border-color 0.25s ease, box-shadow 0.25s ease;
}
.soap-bubble-search:focus-within {
  background: linear-gradient(180deg, rgba(255, 255, 255, 0.20), rgba(255, 255, 255, 0.08));
  border-color: rgba(255, 255, 255, 0.30);
}
.soap-bubble-search-icon { flex: none; opacity: 0.75; }
.soap-bubble-search-input {
  flex: 1;
  min-width: 0;
  border: 0;
  background: none;
  color: #f2f6ff;
  font: inherit;
  font-size: 13px;
  outline: none;
}
.soap-bubble-search-input::placeholder { color: rgba(226, 236, 250, 0.45); }
</style>
