<script setup>
/**
 * AiAssistantPanel —— 玻璃质感的对话面板
 *
 * 只负责"长什么样 / 里面放什么"，定位、开关、拖动都由 AssistantDock 管：
 * 面板的位置依赖球的实时坐标，把定位留在 Dock 才不会出现两处各算一遍。
 *
 * 对话主体仍是 SpaceAiChat（复用同一套接口 / 工具确认 / 流式回复），
 * 这里只把它的三列布局收成单列：面板是"随手问一句"，
 * 完整会话管理仍在 /space/ai/chat。
 */
import { computed, defineAsyncComponent } from 'vue'
import { statusText } from './labels'

const props = defineProps({
  open: { type: Boolean, default: false },
  /** '' | 'settings' | 'memory' */
  panel: { type: String, default: '' },
  status: { type: String, default: 'idle' },
  panelStyle: { type: Object, default: () => ({}) },
  small: { type: Boolean, default: false },
})
const emit = defineEmits(['close', 'set-panel', 'saved'])

const SpaceAiChat = defineAsyncComponent(() => import('../space/SpaceAiChat.vue'))
const AssistantSettings = defineAsyncComponent(() => import('./AssistantSettings.vue'))
const AssistantMemory = defineAsyncComponent(() => import('./AssistantMemory.vue'))

const visible = computed(() => props.open || !!props.panel)
const headText = computed(() => statusText(props.status))

function togglePanel(name) {
  emit('set-panel', props.panel === name ? '' : name)
}
</script>

<template>
  <transition name="dock-pop">
    <section v-if="visible" class="dock-panel bubble-skin" :style="panelStyle"
             role="dialog" aria-label="Y's Assistant">
      <header class="dock-head">
        <div class="dock-title">
          <span class="dot" :class="'is-' + status"></span>
          <b>Y's Assistant</b>
          <em v-if="headText">{{ headText }}</em>
        </div>
        <div class="dock-ops">
          <button type="button" class="dock-btn" :class="{ on: panel === 'settings' }"
                  title="主动交流设置" @click="togglePanel('settings')">设置</button>
          <button type="button" class="dock-btn" :class="{ on: panel === 'memory' }"
                  title="记忆" @click="togglePanel('memory')">记忆</button>
          <button type="button" class="dock-btn" title="收起" @click="emit('close')">收起</button>
        </div>
      </header>

      <div class="dock-body">
        <!-- 对话与两个浮层互斥：同一位置只显示一个，避免叠字 -->
        <SpaceAiChat v-if="open && !panel" />
        <AssistantSettings v-else-if="panel === 'settings'"
                           @close="emit('set-panel', '')" @saved="s => emit('saved', s)" />
        <AssistantMemory v-else-if="panel === 'memory'" @close="emit('set-panel', '')" />
      </div>
    </section>
  </transition>
</template>

<style scoped>
.dock-panel {
  position: fixed;
  z-index: 10;
  pointer-events: auto;
  display: flex;
  flex-direction: column;
  border-radius: 18px;
  overflow: hidden;
  /* 面板必须足够实：它浮在内容卡片之上，太透会让两层文字互相干扰 */
  background: rgba(255, 255, 255, .93);
  -webkit-backdrop-filter: var(--glass-blur);
  backdrop-filter: var(--glass-blur);
  border: 1px solid var(--hairline);
  box-shadow: 0 24px 64px rgba(16, 24, 40, .22);
}

.dock-head {
  display: flex; align-items: center; justify-content: space-between;
  gap: 10px; padding: 11px 14px;
  border-bottom: 1px solid var(--hairline);
}
.dock-title { display: flex; align-items: center; gap: 8px; font-size: 12.5px; }
.dock-title b { font-weight: 600; }
.dock-title em { font-style: normal; font-size: 11px; color: var(--ink-3); }

.dot { width: 7px; height: 7px; border-radius: 50%; background: var(--ink-3); }
.dot.is-thinking { background: var(--warn); box-shadow: 0 0 0 3px color-mix(in srgb, var(--warn) 18%, transparent); }
.dot.is-responding, .dot.is-speaking, .dot.is-listening {
  background: var(--accent); box-shadow: 0 0 0 3px var(--gbtn-tint-accent);
}
.dot.is-success { background: var(--ok); }
.dot.is-error { background: var(--danger); }
.dot.is-greeting { background: var(--ok); box-shadow: 0 0 0 3px color-mix(in srgb, var(--ok) 16%, transparent); }
.dot.is-notification { background: var(--accent); animation: dotPulse 1.2s ease-in-out infinite; }
@keyframes dotPulse { 0%, 100% { opacity: .45; } 50% { opacity: 1; } }

.dock-btn {
  border: none; border-radius: 8px; padding: 5px 11px;
  font-size: 11.5px; color: var(--ink-2); cursor: pointer;
  background: var(--gbtn-bg); box-shadow: var(--gbtn-rim);
}
.dock-btn:hover { background: var(--gbtn-bg-hover); }
.dock-btn.on { background: var(--gbtn-tint-accent); color: var(--accent); }

.dock-body { flex: 1; min-height: 0; overflow: hidden; background: transparent; }

/* SpaceAiChat 原本是整页三列布局（240px 会话栏 + 消息区），
   在面板里会把消息区挤到 216px、气泡溢出面板。这里收成单列并隐藏会话栏。 */
.dock-body :deep(.ai-page) { height: 100%; min-height: 0; background: transparent; }
.dock-body :deep(.ai-page-inner) {
  grid-template-columns: minmax(0, 1fr) !important;
  padding: 0; gap: 0;
}
.dock-body :deep(.conv-panel) { display: none !important; }
/* 面板自带页头，再叠一层聊天标题会把 520px 挤得没法看 */
.dock-body :deep(.chat-bar) { display: none; }
.dock-body :deep(.chat-scroll) { padding: 14px 16px 8px; }
.dock-body :deep(.composer-wrap) { padding: 10px 14px 10px; }
.dock-body :deep(.composer) { padding: 0 12px 12px; }

.dock-pop-enter-active, .dock-pop-leave-active {
  transition: opacity .2s var(--ease), transform .26s cubic-bezier(.3, 1.3, .45, 1);
}
.dock-pop-enter-from, .dock-pop-leave-to { opacity: 0; transform: translateY(12px) scale(.985); }

/* 移动端：全屏 */
@media (max-width: 760px) {
  .dock-panel {
    position: fixed !important; inset: 0 !important;
    width: 100vw !important; height: 100vh !important;
    border-radius: 0;
    z-index: 90;
  }
}

@media (prefers-reduced-motion: reduce) {
  .dock-pop-enter-active, .dock-pop-leave-active { transition: opacity .01s; }
  .dot.is-notification { animation: none; }
}
</style>
