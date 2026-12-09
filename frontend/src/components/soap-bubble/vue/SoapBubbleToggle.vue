<script setup>
/**
 * SoapBubbleToggle — 源 system.tsx:309 的 Vue 移植。
 * 弹簧几何与源逐值一致：track 64×28·s、thumb 38×24·s、bleed 14·s、
 * k=260、damping=max(10, 32-12·jiggle)、settled 阈值 0.02/0.35。
 */
import { ref, computed, watch, onMounted, onBeforeUnmount } from 'vue';
import { useSoapBubble, soapBubbleSystemDefaults, jiggleOf } from './use-soap-bubble';

const props = defineProps({
  checked: { type: Boolean, default: false },
  color: { type: String, default: '#34c759' },
  scale: { type: Number, default: 1 },
  disabled: { type: Boolean, default: false },
  material: { type: Object, default: () => ({}) },
});
const emit = defineEmits(['update:checked', 'click']);

const root = ref(null);
const thumb = ref(null);
const canvas = ref(null);
const pressed = ref(false);
const moving = ref(false);
const lens = computed(() => pressed.value || moving.value);
const s = computed(() => Math.min(12, Math.max(0.5, props.scale)));
const { ready, tuning, setLayer, follow } = useSoapBubble({
  host: thumb,
  canvas,
  material: props.material,
  pointerTarget: root,
  defaults: { ...soapBubbleSystemDefaults, bevel: 9 },
});
const jiggle = ref(1);
watch(tuning, (value) => {
  jiggle.value = jiggleOf(value.wobble);
}, { immediate: true });

const track = computed(() => ({ width: 64 * s.value, height: 28 * s.value }));
const thumbSize = computed(() => ({ width: 38 * s.value, height: 24 * s.value }));
const inset = computed(() => (track.value.height - thumbSize.value.height) / 2);
const bleed = computed(() => 14 * s.value);
const travel = computed(() => track.value.width - thumbSize.value.width - inset.value * 2);
const motion = ref({ position: props.checked ? 1 : 0, velocity: 0, frame: 0 });

const place = () => {
  const { position } = motion.value;
  const center = inset.value + thumbSize.value.width / 2 + position * travel.value;
  if (thumb.value)
    thumb.value.style.transform = `translate(${center}px, -50%) translateX(-50%)`;
  setLayer({
    x: bleed.value,
    y: bleed.value,
    width: track.value.width,
    height: track.value.height,
    radius: track.value.height / 2,
    fill: Math.min(1, Math.max(0, position)),
    track: 'rgb(120 120 128 / 0.22)',
    from: props.color,
  });
};
watch([() => props.checked, ready], () => place(), { immediate: true });
onMounted(place);

watch(lens, () => follow(450));
watch(pressed, (value) => {
  if (!value) return;
  const release = () => {
    pressed.value = false;
  };
  window.addEventListener('pointerup', release);
  window.addEventListener('pointercancel', release);
  onBeforeUnmount(() => {
    window.removeEventListener('pointerup', release);
    window.removeEventListener('pointercancel', release);
  });
});
watch(() => props.checked, (on) => {
  const state = motion.value;
  const target = on ? 1 : 0;
  if (
    matchMedia('(prefers-reduced-motion: reduce)').matches ||
    Math.abs(target - state.position) + Math.abs(state.velocity) < 1e-3
  ) {
    state.position = target;
    state.velocity = 0;
    place();
    return;
  }
  moving.value = true;
  let last = 0;
  const step = (now) => {
    const dt = last ? Math.min(1 / 30, (now - last) / 1000) : 1 / 60;
    last = now;
    const damping = Math.max(10, 32 - 12 * jiggle.value);
    state.velocity += ((target - state.position) * 260 - state.velocity * damping) * dt;
    state.position += state.velocity * dt;
    place();
    if (Math.abs(target - state.position) < 0.02 && Math.abs(state.velocity) < 0.35)
      moving.value = false;
    if (Math.abs(target - state.position) + Math.abs(state.velocity) < 1e-3) {
      state.position = target;
      state.velocity = 0;
      place();
      state.frame = 0;
      moving.value = false;
      return;
    }
    state.frame = requestAnimationFrame(step);
  };
  cancelAnimationFrame(state.frame);
  state.frame = requestAnimationFrame(step);
});

const hostStyle = computed(() => ({
  width: `${track.value.width}px`,
  height: `${track.value.height}px`,
  fontSize: `${16 * s.value}px`,
  '--soap-bubble-control-bleed': `${bleed.value}px`,
  '--soap-bubble-toggle-color': props.color,
  '--soap-bubble-thumb-width': `${thumbSize.value.width}px`,
  '--soap-bubble-thumb-height': `${thumbSize.value.height}px`,
}));
const toggle = () => {
  emit('update:checked', !props.checked);
  emit('click');
};
</script>

<template>
  <button
    ref="root"
    type="button"
    role="switch"
    class="soap-bubble-toggle"
    :aria-checked="checked"
    :disabled="disabled"
    :style="hostStyle"
    :data-soap-bubble-ready="ready ? '' : undefined"
    :data-lens="lens ? '' : undefined"
    @click="toggle"
    @pointerdown="pressed = true"
  >
    <canvas ref="canvas" class="soap-bubble-control-canvas" aria-hidden="true"></canvas>
    <span ref="thumb" class="soap-bubble-toggle-thumb"></span>
  </button>
</template>
