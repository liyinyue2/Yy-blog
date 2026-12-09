<script setup>
/**
 * SoapBubbleMaterial — 共享材质 provider（源 system.tsx:215 的 context 版本）。
 * 子树内所有 soap-bubble 组件叠加同一份材质 + backdrop。
 */
import { provideSoapBubbleMaterial } from './use-soap-bubble';

const props = defineProps({
  material: { type: Object, default: () => ({}) },
});
provideSoapBubbleMaterial(props.material);
</script>

<template>
  <slot></slot>
</template>
