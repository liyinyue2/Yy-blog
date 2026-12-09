<script setup>
/**
 * SoapBubbleSurface — reactdrops SoapBubbleSurface 的 Vue 移植（源 system.tsx:202）。
 * 偏差记录：radius 以 px 直写 --soap-bubble-radius（源用 radius/16 em，
 * 依赖宿主 font-size；px 更可控），其余 host/canvas 结构、data 属性、
 * fallback 路径与源一致。
 */
import { ref, computed, onMounted, onBeforeUnmount } from 'vue';
import { useSoapBubble } from './use-soap-bubble';

const props = defineProps({
  as: { type: String, default: 'div' },
  /** true 接指针互动；number 为 wobble 系数（源语义）。 */
  interactive: { type: [Boolean, Number], default: true },
  radius: { type: Number, default: 24 },
  material: { type: Object, default: () => ({}) },
});

const host = ref(null);
const canvas = ref(null);
const wobbleFactor = typeof props.interactive === 'number' ? props.interactive : 1;

// 2026-12-09 对照官方排查结论：官方 hero 面 thickness=480/oilEdge=18 配大圆角；
// 小控件（34px 钮、40px pill）沿用会画出内框环与彩虹油带。改为随宿主最小边缩放：
// thickness≈1.2×minEdge、oilEdge≈0.3×minEdge，小控件膜带贴边、大面保持官方值。
const sizeMat = ref({});
let ro = null;
onMounted(() => {
  const clamp = (v, lo, hi) => Math.min(hi, Math.max(lo, v));
  const read = () => {
    const el = host.value;
    if (!el) return;
    const minEdge = Math.min(el.clientWidth, el.clientHeight);
    if (minEdge <= 0) return;
    sizeMat.value = {
      thickness: Math.round(clamp(minEdge * 1.2, 24, 480)),
      oilEdge: Math.round(clamp(minEdge * 0.3, 0, 18)),
    };
  };
  read();
  ro = new ResizeObserver(read);
  if (host.value) ro.observe(host.value);
});
onBeforeUnmount(() => ro?.disconnect());

const mergedMaterial = computed(() => ({ ...sizeMat.value, ...props.material }));
const { ready } = useSoapBubble({
  host,
  canvas,
  interactive: props.interactive !== false,
  material: mergedMaterial,
  defaults: { radius: props.radius, wobble: 0.4 * wobbleFactor },
});
const hostStyle = computed(() => ({ '--soap-bubble-radius': `${props.radius}px` }));
</script>

<template>
  <component
    :is="as"
    ref="host"
    class="soap-bubble-surface"
    :style="hostStyle"
    data-soap-bubble=""
    :data-soap-bubble-ready="ready ? '' : undefined"
  >
    <canvas ref="canvas" class="soap-bubble-surface-canvas" aria-hidden="true"></canvas>
    <slot></slot>
  </component>
</template>
