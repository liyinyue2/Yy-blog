/**
 * GlassSearchBar — 液态玻璃搜索框
 *
 * 源码来源：mianbeishiwole/Liquid-Glass-Vue `src/components/input/GlassSearchBar.vue`（MIT）
 * 改造：聚焦光晕改为中性冷灰；暴露 inputEl 供外部 Ctrl+K 聚焦；
 *       追加 clear 事件与 keyup 原样透出，保持宿主逻辑不变。
 */
<template>
  <div :class="['glass', 'glass-search', { 'glass-search--focused': focused }]" :style="baseStyle">
    <svg class="glass-search__icon" width="18" height="18" viewBox="0 0 24 24" fill="none"
         stroke="currentColor" stroke-width="2">
      <circle cx="11" cy="11" r="8" />
      <line x1="21" y1="21" x2="16.65" y2="16.65" />
    </svg>
    <input
      ref="inputEl"
      class="glass-search__input ts-input"
      type="search"
      :value="modelValue"
      :placeholder="placeholder"
      :disabled="disabled"
      @input="$emit('update:modelValue', $event.target.value)"
      @focus="focused = true; $emit('focus', $event)"
      @blur="focused = false; $emit('blur', $event)"
      @keyup="$emit('keyup', $event)"
      @keyup.enter="$emit('search', modelValue)"
    />
    <button v-if="modelValue" type="button" class="glass-search__clear" aria-label="清空搜索"
            @click="$emit('update:modelValue', ''); $emit('clear')">
      <svg width="16" height="16" viewBox="0 0 24 24" fill="currentColor">
        <path d="M12 2C6.47 2 2 6.47 2 12s4.47 10 10 10 10-4.47 10-10S17.53 2 12 2zm5 13.59L15.59 17 12 13.41 8.41 17 7 15.59 10.59 12 7 8.41 8.41 7 12 10.59 15.59 7 17 8.41 13.41 12 17 15.59z" />
      </svg>
    </button>
  </div>
</template>

<script setup>
import { ref } from 'vue'
import { useGlassStyle } from './useGlass.js'

defineProps({
  modelValue: { type: String, default: '' },
  placeholder: { type: String, default: '搜索' },
  disabled: { type: Boolean, default: false },
  variant: { type: String, default: 'light' },
  settings: { type: Object, default: null },
})

defineEmits(['update:modelValue', 'search', 'keyup', 'clear', 'focus', 'blur'])

const { style: baseStyle } = useGlassStyle()
const focused = ref(false)
const inputEl = ref(null)

defineExpose({
  inputEl,
  focus: () => inputEl.value?.focus(),
  select: () => inputEl.value?.select(),
})
</script>

<style scoped>
.glass-search {
  display: flex;
  align-items: center;
  padding: 10px 14px;
  border-radius: 14px;
  transition:
    border-color 0.3s ease,
    box-shadow 0.35s cubic-bezier(0.34, 1.56, 0.64, 1),
    background 0.3s ease,
    transform 0.3s cubic-bezier(0.34, 1.56, 0.64, 1);
}
.glass-search:hover {
  background: rgba(255, 255, 255, 0.55);
  border-color: rgba(255, 255, 255, 0.85);
}
/* 聚焦：中性冷灰光晕 */
.glass-search--focused {
  border-color: rgba(140, 152, 170, 0.65);
  box-shadow: 0 0 0 4px rgba(130, 146, 168, 0.16), 0 0 20px rgba(130, 146, 168, 0.12);
  background: rgba(255, 255, 255, 0.62);
}
.glass-search__icon {
  flex-shrink: 0;
  color: rgba(100, 106, 116, 0.55);
  margin-right: 8px;
  position: relative;
  z-index: 2;
}
.glass-search__input {
  flex: 1;
  border: none;
  outline: none;
  background: transparent;
  color: #22262e;
  font-size: 14px;
  font-family: inherit;
  min-width: 0;
}
.glass-search__input::placeholder { color: rgba(100, 106, 116, 0.48); }
.glass-search__input::-webkit-search-cancel-button { display: none; }
.glass-search__clear {
  display: flex;
  align-items: center;
  background: none;
  border: none;
  cursor: pointer;
  color: rgba(100, 106, 116, 0.5);
  padding: 2px;
  margin-left: 6px;
  border-radius: 50%;
  position: relative;
  z-index: 2;
}
.glass-search__clear:hover { color: #22262e; }
</style>
