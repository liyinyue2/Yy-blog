<script setup>
/**
 * SoapBubbleIconButton — 源 system.tsx:621。圆钮；aria-label 必填
 * （透传 attrs），尺寸由使用方 class/style 控制（同源）。
 */
import SoapBubbleSurface from './SoapBubbleSurface.vue';

const props = defineProps({
  type: { type: String, default: 'button' },
  disabled: { type: Boolean, default: false },
  ariaLabel: { type: String, default: '' },
  material: { type: Object, default: () => ({}) },
});
</script>

<template>
  <SoapBubbleSurface
    as="button"
    class="soap-bubble-icon-button"
    :radius="9999"
    :interactive="true"
    :material="material"
    :type="type"
    :disabled="disabled"
    :aria-label="ariaLabel || undefined"
  >
    <span class="soap-bubble-button-content"><slot></slot></span>
  </SoapBubbleSurface>
</template>
