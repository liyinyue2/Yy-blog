<script setup>
/** 待办事项 —— /api/workspace/todos（content / done / due / priority） */
import { ref, computed, onMounted } from 'vue'
import { api, asList, errOf } from '../api/client'
import { vSlideBall } from '../directives/slideBall'
import { PRIORITIES, priorityOf } from './priority'
import GlassSurface from '../components/vue-bits/GlassSurface.vue'
import GlassButton from '../components/vue-bits/GlassButton.vue'

const items = ref([])
const text = ref('')
const due = ref('')
const priority = ref(0)
const filter = ref('all')
const note = ref('')
const loading = ref(true)

const load = async () => {
  const r = await api('/api/workspace/todos?limit=100')
  if (r.ok) items.value = asList(r.data)
  loading.value = false
}
const shown = computed(() => filter.value === 'all' ? items.value
  : filter.value === 'open' ? items.value.filter(t => !t.done)
  : items.value.filter(t => t.done))

const add = async () => {
  const content = text.value.trim()
  if (!content) { note.value = '先写点什么。'; return }
  const r = await api('/api/workspace/todos', {
    method: 'POST', body: JSON.stringify({ content, done: false, due: due.value, priority: priority.value }),
  })
  if (r.ok) { text.value = ''; due.value = ''; priority.value = 0; note.value = ''; load() }
  else note.value = errOf(r.data, '添加失败')
}
const toggle = async t => {
  await api('/api/workspace/todos/' + t.id, {
    method: 'PUT', body: JSON.stringify({ content: t.content, done: !t.done, due: t.due || '', priority: t.priority || 0 }),
  })
  load()
}
const del = async t => {
  await api('/api/workspace/todos/' + t.id, { method: 'DELETE' })
  load()
}
const overdue = t => t.due && !t.done && t.due < new Date().toISOString().slice(0, 10)
onMounted(load)
</script>

<template>
  <section class="space-page">
    <header class="sp-head">
      <div><h2>待办事项</h2><p class="hint">未完成 {{ items.filter(t => !t.done).length }} 项 · 共 {{ items.length }} 项</p></div>
      <div class="seg" v-slide-ball>
        <button type="button" class="chip" :class="{ 'is-active': filter === 'all' }" @click="filter = 'all'">全部</button>
        <button type="button" class="chip" :class="{ 'is-active': filter === 'open' }" @click="filter = 'open'">未完成</button>
        <button type="button" class="chip" :class="{ 'is-active': filter === 'done' }" @click="filter = 'done'">已完成</button>
      </div>
    </header>

    <form class="card add-row" @submit.prevent="add">
      <input v-model="text" placeholder="要做什么？" maxlength="500" />
      <input v-model="due" type="date" aria-label="截止日期" />
      <select v-model.number="priority" aria-label="优先级">
        <option v-for="p in PRIORITIES" :key="p.value" :value="p.value">{{ p.label }}</option>
      </select>
      <GlassButton type="submit" class="todo-add" :width="76" :height="36" :radius="12">添加</GlassButton>
      <span v-if="note" class="hint">{{ note }}</span>
    </form>

    <ul class="card todo-full">
      <li v-for="t in shown" :key="t.id">
        <GlassSurface class="tick" :class="{ on: t.done }" :width="19" :height="19"
                      :border-radius="6" :border-width="0.16" :blur="3" :opacity="0.93"
                      :brightness="50" :background-opacity="0" :saturation="1.1"
                      :refraction="false" :red-offset="0" :green-offset="0" :blue-offset="0"
                      role="button" tabindex="0"
                      :aria-label="t.done ? '标记未完成' : '标记完成'"
                      @click="toggle(t)"
                      @keydown.enter="toggle(t)" @keydown.space.prevent="toggle(t)">
          <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M5 12.5 10 17l9-10"/></svg>
        </GlassSurface>
        <div class="body">
          <span :class="{ done: t.done }">{{ t.content }}</span>
          <em class="g-tag" :class="'p-' + priorityOf(t.priority).tone">{{ priorityOf(t.priority).label }}</em>
          <em v-if="t.due" class="g-tag" :class="{ danger: overdue(t) }">{{ overdue(t) ? '逾期 ' : '' }}{{ t.due }}</em>
        </div>
        <GlassButton class="todo-del" plain :width="52" :height="26" :radius="9" @click="del(t)">删除</GlassButton>
      </li>
      <li v-if="!shown.length && !loading" class="hint pad">这里空空如也。</li>
    </ul>
  </section>
</template>

<style scoped>
/* ---------- vue-bits GlassSurface 迁移（2026-12-08）----------
   tick / 删除 / 添加 三个交互件改走官方玻璃组件；外观规则照抄
   SpaceDashboard 的先例（折射玻璃承担质感，scoped 只补尺寸与状态）。 */
.todo-full .tick {
  flex: none;
  width: 19px !important; height: 19px !important;
  border-radius: 6px !important;
  cursor: pointer;
  color: transparent;
  transition: background .25s var(--ease-jelly, ease),
              box-shadow var(--gl-t-fast, 160ms) var(--gl-ease, ease),
              transform var(--gl-t-fast, 160ms) var(--gl-ease, ease);
}
.todo-full .tick:hover {
  background: rgba(255, 255, 255, 0.28) !important;
  box-shadow:
    inset 0 1px 0 rgba(255, 255, 255, 0.95),
    inset 0 -1px 0 rgba(255, 255, 255, 0.40),
    0 6px 14px -7px rgba(84, 96, 140, 0.34) !important;
  transform: translateY(-1px);
}
.todo-full .tick:active { transform: scale(var(--gl-press-scale, 0.965)); }
.todo-full .tick svg {
  width: 12px; height: 12px;
  fill: none; stroke: #fff; stroke-width: 3; stroke-linecap: round; stroke-linejoin: round;
  opacity: 0; transition: opacity .2s var(--ease-jelly, ease);
}
.todo-full .tick.on {
  background: linear-gradient(180deg, #8a93f4, #6366f1) !important;
  box-shadow: inset 0 0 0 1px rgba(255, 255, 255, .55), 0 2px 7px rgba(99, 102, 241, .40) !important;
}
.todo-full .tick.on svg { opacity: 1; }
.todo-full .tick :deep(.glass-surface__content) { padding: 0; }

/* 删除：沿用「悬停行才显形」的旧行为（原 .g-btn--sm.danger 规则随类名消失） */
.todo-del { flex: none; opacity: 0; transition: opacity .15s ease; }
.todo-full li:hover .todo-del,
.todo-full li .todo-del:focus-within { opacity: 1; }
.todo-del :deep(.gs-btn) { color: #fca5a5; }

/* 添加：主操作保留一点蓝色墨色作层级提示，玻璃本体仍是官方中性款 */
.todo-add :deep(.gs-btn) { color: #dbe7ff; font-weight: 500; }
</style>
