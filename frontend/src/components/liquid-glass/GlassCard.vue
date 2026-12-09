/**
 * GlassCard — 液态玻璃卡片
 *
 * 源码来源：mianbeishiwole/Liquid-Glass-Vue `src/components/containers/GlassCard.vue`（MIT）
 * 改造：默认 variant 改为 light，阴影收敛为「柔和环境光」，
 *       圆角与内高光沿用原实现。
 */
<template>
  <div :class="classes" :style="[baseStyle, cardStyle]" @click="$emit('click', $event)">
    <div class="glass-content">
      <slot />
    </div>
  </div>
</template>

<script setup>
import { computed } from 'vue'
import { useGlassStyle, useGlassClasses } from './useGlass.js'

const props = defineProps({
  padding: { type: [Number, String], default: 20 },
  borderRadius: { type: [Number, String], default: 20 },
  elevation: { type: Number, default: 2 },
  variant: { type: String, default: 'light' },
  interactive: { type: Boolean, default: false },
  settings: { type: Object, default: null },
})

defineEmits(['click'])

const { style: baseStyle } = useGlassStyle(props)
const classes = useGlassClasses(props)

const cardStyle = computed(() => {
  const spread = [0, 10, 20, 30, 40][props.elevation] || 20
  return {
    padding: typeof props.padding === 'number' ? `${props.padding}px` : props.padding,
    borderRadius: typeof props.borderRadius === 'number' ? `${props.borderRadius}px` : props.borderRadius,
    boxShadow: `0 ${spread / 3}px ${spread}px rgba(84, 96, 140, 0.12), inset 0 1px 1px rgba(255,255,255,0.55)`,
  }
})
</script>

<style scoped>
.glass-content {
  position: relative;
  z-index: 2;
}
</style>
