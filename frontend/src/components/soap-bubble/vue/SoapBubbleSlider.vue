<script setup>
/**
 * SoapBubbleSlider — 源 system.tsx:489 的 Vue 移植。
 * thumb 38×26·s、trackHeight 6·s、height 44·s、bleed 16·s；
 * ResizeObserver 量宽；拖动时 follow(400)，静止 follow(250)。
 */
import { ref, computed, watch, onMounted, onBeforeUnmount } from 'vue';
import { useSoapBubble, soapBubbleSystemDefaults } from './use-soap-bubble';

const props = defineProps({
  modelValue: { type: Number, default: 50 },
  min: { type: Number, default: 0 },
  max: { type: Number, default: 100 },
  step: { type: Number, default: 1 },
  from: { type: String, default: '#0a84ff' },
  to: { type: String, default: undefined },
  disabled: { type: Boolean, default: false },
  label: { type: String, default: 'Value' },
  scale: { type: Number, default: 1 },
  material: { type: Object, default: () => ({}) },
});
const emit = defineEmits(['update:modelValue']);

const root = ref(null);
const thumb = ref(null);
const canvas = ref(null);
const width = ref(0);
const active = ref(false);
const s = computed(() => Math.min(12, Math.max(0.5, props.scale)));
const { ready, setLayer, follow } = useSoapBubble({
  host: thumb,
  canvas,
  material: props.material,
  pointerTarget: root,
  defaults: { ...soapBubbleSystemDefaults, bevel: 8 },
});
const thumbSize = computed(() => ({ width: 38 * s.value, height: 26 * s.value }));
const trackHeight = computed(() => 6 * s.value);
const height = computed(() => 44 * s.value);
const bleed = computed(() => 16 * s.value);
const current = computed(() =>
  Math.min(props.max, Math.max(props.min, props.modelValue)),
);
const fraction = computed(() =>
  props.max > props.min ? (current.value - props.min) / (props.max - props.min) : 0,
);
const center = computed(
  () => thumbSize.value.width / 2 + fraction.value * Math.max(0, width.value - thumbSize.value.width),
);

let observer = null;
onMounted(() => {
  const element = root.value;
  if (!element) return;
  observer = new ResizeObserver(() => {
    width.value = element.clientWidth;
  });
  observer.observe(element);
  width.value = element.clientWidth;
});
onBeforeUnmount(() => observer?.disconnect());

watch([width, center, ready, active, () => props.from, () => props.to], () => {
  if (!width.value) return;
  setLayer({
    x: bleed.value,
    y: bleed.value + (height.value - trackHeight.value) / 2,
    width: width.value,
    height: trackHeight.value,
    radius: trackHeight.value / 2,
    fill: center.value / width.value,
    track: 'rgb(120 120 128 / 0.2)',
    from: props.from,
    to: props.to,
  });
  follow(active.value ? 400 : 250);
});
watch(active, (value) => {
  if (!value) return;
  follow(400);
  const release = () => {
    active.value = false;
  };
  window.addEventListener('pointerup', release);
  window.addEventListener('pointercancel', release);
  onBeforeUnmount(() => {
    window.removeEventListener('pointerup', release);
    window.removeEventListener('pointercancel', release);
  });
});

const hostStyle = computed(() => ({
  height: `${height.value}px`,
  fontSize: `${16 * s.value}px`,
  '--soap-bubble-control-bleed': `${bleed.value}px`,
  '--soap-bubble-thumb-width': `${thumbSize.value.width}px`,
  '--soap-bubble-thumb-height': `${thumbSize.value.height}px`,
}));
const onInput = (event) => {
  emit('update:modelValue', Number(event.target.value));
};
</script>

<template>
  <div
    ref="root"
    class="soap-bubble-slider"
    :style="hostStyle"
    data-soap-bubble=""
    :data-soap-bubble-ready="ready ? '' : undefined"
    :data-active="active ? '' : undefined"
    :data-disabled="disabled ? '' : undefined"
  >
    <canvas ref="canvas" class="soap-bubble-control-canvas" aria-hidden="true"></canvas>
    <span ref="thumb" class="soap-bubble-slider-thumb" :style="{ left: center + 'px' }"></span>
    <input
      type="range"
      class="soap-bubble-slider-input"
      :aria-label="label"
      :min="min"
      :max="max"
      :step="step"
      :value="current"
      :disabled="disabled"
      @input="onInput"
      @pointerdown="active = true"
      @keydown="active = true"
    />
  </div>
</template>
