<script setup>
/**
 * 球旁主动气泡（一次只显示 1 条）
 *
 * 位置由 Dock 算好后通过 `style` 传入：气泡必须跟随可拖动的球，
 * 所以它挂在 Dock 层而不是页面里（挂页面会随路由销毁）。
 *
 * 关闭的三种真实途径：点 ×、点「去看看」跳转、超时隐藏。
 * 三者都只是"关闭气泡"，状态机的回落由 `close` 事件驱动 ——
 * 组件自己不会去改 assistant 状态，避免"球自己动"的假象。
 */
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { muteKind, settingKeyOf, SWITCH_LABEL } from './events'

const props = defineProps({
  event: { type: Object, required: true },
  style: { type: Object, default: () => ({}) },
  autoHideMs: { type: Number, default: 12000 },
})
const emit = defineEmits(['close', 'action'])

const text = computed(() => (props.event && props.event.text) || '')
const action = computed(() => (props.event && props.event.action) || null)
const isGreeting = computed(() => props.event && props.event.kind === 'greeting')
/** 关闭这类提醒后的短暂回执（1.6s 后自动关闭气泡） */
const notice = ref('')
const muteLabel = computed(() => SWITCH_LABEL[settingKeyOf(props.event && props.event.kind)] || '这类提醒')

let hideTimer = null
let noticeTimer = null
onMounted(() => {
  if (props.autoHideMs > 0) {
    hideTimer = setTimeout(() => emit('close'), props.autoHideMs)
  }
})
onBeforeUnmount(() => {
  if (hideTimer) { clearTimeout(hideTimer); hideTimer = null }
  if (noticeTimer) { clearTimeout(noticeTimer); noticeTimer = null }
})

async function onMute() {
  if (notice.value) return
  if (hideTimer) { clearTimeout(hideTimer); hideTimer = null }
  const r = await muteKind(props.event && props.event.kind)
  notice.value = r.message
  noticeTimer = setTimeout(() => emit('close'), 1600)
}
</script>

<template>
  <div class="asst-bubble bubble-skin" :class="{ 'is-greeting': isGreeting }" :style="style"
       role="status" aria-live="polite">
    <div class="bubble-main">
      <span class="bubble-mark" aria-hidden="true"></span>
      <p class="bubble-text">{{ notice || text }}</p>
    </div>
    <div class="bubble-ops">
      <template v-if="notice">
        <span class="bubble-done" aria-hidden="true">✓</span>
      </template>
      <template v-else>
        <button v-if="action && action.to" type="button" class="bubble-go"
                @click="emit('action', event)">{{ action.label || '去看看' }}</button>
        <button type="button" class="bubble-mute" :title="`不再提醒：${muteLabel}`"
                @click="onMute">这类不再提醒</button>
        <button type="button" class="bubble-x" title="关闭" aria-label="关闭" @click="emit('close')">×</button>
      </template>
    </div>
  </div>
</template>

<style scoped>
/* 玻璃材质：全部走 tokens.css 的变量，不新造色值、不改全局样式文件 */
.asst-bubble {
  position: fixed;
  z-index: 80;
  pointer-events: auto;
  display: flex;
  flex-direction: column;
  align-items: stretch;
  gap: 0;
  padding: 11px 13px 9px;
  border-radius: 14px;
  background: var(--glass-bg-strong);
  -webkit-backdrop-filter: var(--glass-blur-thin);
  backdrop-filter: var(--glass-blur-thin);
  border: 1px solid var(--hairline);
  box-shadow: var(--gbtn-rim), var(--gbtn-shadow);
  animation: bubbleIn .26s cubic-bezier(.3, 1.3, .45, 1);
}
@keyframes bubbleIn {
  from { opacity: 0; transform: translateY(8px) scale(.98); }
  to { opacity: 1; transform: translateY(0) scale(1); }
}

.bubble-main { display: flex; align-items: flex-start; gap: 9px; }

.bubble-mark {
  flex: none;
  width: 7px; height: 7px;
  margin-top: 7px;
  border-radius: 50%;
  background: var(--accent);
  box-shadow: 0 0 0 3px var(--gbtn-tint-accent);
}
.is-greeting .bubble-mark { background: var(--ok); box-shadow: 0 0 0 3px color-mix(in srgb, var(--ok) 18%, transparent); }

.bubble-text {
  margin: 0;
  flex: 1;
  min-width: 0;
  font-size: 13px;
  line-height: 1.6;
  color: var(--ink);
  word-break: break-word;
}

/* 操作区：与正文分两行，保证点击目标 ≥28px、彼此有间隔、主次分明 */
.bubble-ops {
  display: flex; align-items: center; justify-content: flex-end;
  gap: 8px; min-height: 28px; margin-top: 8px;
}

.bubble-go {
  border: none;
  border-radius: 8px;
  min-height: 28px;
  padding: 0 12px;
  font-size: 12px;
  color: var(--accent);
  background: var(--gbtn-tint-accent);
  cursor: pointer;
  white-space: nowrap;
}
.bubble-go:hover { background: var(--gbtn-bg-hover); }

.bubble-x {
  width: 28px; height: 28px;
  display: grid; place-items: center;
  border: none; border-radius: 7px;
  background: none;
  color: var(--ink-3);
  font-size: 16px; line-height: 1;
  cursor: pointer;
}
.bubble-x:hover { background: var(--gbtn-bg-soft); color: var(--ink); }

/* 次级操作：弱于主操作但不至于不可见，hover 才加深 */
.bubble-mute {
  border: none; border-radius: 7px; min-height: 28px; padding: 0 10px;
  background: none; color: var(--ink-3);
  font-size: 12px; cursor: pointer; white-space: nowrap; opacity: .8;
  transition: opacity .15s, background .15s, color .15s;
}
.bubble-mute:hover { background: var(--gbtn-bg-soft); color: var(--ink); }
.bubble-done { font-size: 12px; color: var(--ok); padding: 0 4px; }

@media (max-width: 760px) {
  .asst-bubble { border-radius: 12px; }
  .bubble-ops { flex-wrap: wrap; justify-content: flex-start; }
}

@media (prefers-reduced-motion: reduce) {
  .asst-bubble { animation: none; }
}
</style>
