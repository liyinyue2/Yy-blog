/**
 * GlassPanel — 液态玻璃面板（可容纳复杂内容）
 *
 * 源码来源：mianbeishiwole/Liquid-Glass-Vue `src/components/containers/GlassPanel.vue`（MIT）
 * 改造：默认 variant 为 light，圆角 22，padding 24。
 */
<template>
  <div :class="classes" :style="[baseStyle, panelStyle]">
    <div class="glass-content">
      <slot />
    </div>
  </div>
</template>

<script setup>
import { computed } from 'vue'
import { useGlassStyle, useGlassClasses } from './useGlass.js'

const props = defineProps({
  padding: { type: [Number, String], default: 24 },
  borderRadius: { type: [Number, String], default: 22 },
  variant: { type: String, default: 'light' },
  interactive: { type: Boolean, default: false },
  settings: { type: Object, default: null },
})

const { style: baseStyle } = useGlassStyle(props)
const classes = useGlassClasses(props)

const panelStyle = computed(() => ({
  padding: typeof props.padding === 'number' ? `${props.padding}px` : props.padding,
  borderRadius: typeof props.borderRadius === 'number' ? `${props.borderRadius}px` : props.borderRadius,
}))
</script>

<style scoped>
.glass-content {
  position: relative;
  z-index: 2;
}
</style>
