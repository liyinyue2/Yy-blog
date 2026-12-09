<script setup>
/**
 * SoapBubbleButton — 源 system.tsx:273。泡膜 pill 按钮；
 * 内容包 span.soap-bubble-button-content 置于膜之上（源同构）。
 */
import SoapBubbleSurface from './SoapBubbleSurface.vue';

const props = defineProps({
  type: { type: String, default: 'button' },
  disabled: { type: Boolean, default: false },
  radius: { type: Number, default: 9999 },
  material: { type: Object, default: () => ({}) },
});
</script>

<template>
  <SoapBubbleSurface
    as="button"
    class="soap-bubble-button"
    :radius="radius"
    :interactive="true"
    :material="material"
    :type="type"
    :disabled="disabled"
  >
    <span class="soap-bubble-button-content"><slot></slot></span>
  </SoapBubbleSurface>
</template>
