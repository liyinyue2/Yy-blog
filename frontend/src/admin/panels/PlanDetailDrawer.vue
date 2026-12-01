<script setup>
/**
 * 计划详情抽屉 —— 阶段、任务、进度、建议（只读）
 * 进度全部来自后端按 todos.done/due 的现算结果，前端不做任何估算。
 */
import { ref, computed, watch } from 'vue'
import { api, errOf } from '../../api/client'

const props = defineProps({ projectId: { type: Number, default: 0 } })
const emit = defineEmits(['close'])

const detail = ref(null)
const progress = ref(null)
const state = ref('loading')
const note = ref('')

const load = async () => {
  if (!props.projectId) return
  state.value = 'loading'; note.value = ''
  const [d, p] = await Promise.all([
    api(`/api/space/plans/${props.projectId}`),
    api(`/api/space/plans/${props.projectId}/progress`),
  ])
  if (!d.ok) { state.value = 'error'; note.value = errOf(d.data, '该项目还没有分阶段计划'); return }
  detail.value = d.data
  progress.value = p.ok ? p.data : null
  state.value = 'ok'
}
watch(() => props.projectId, load, { immediate: true })

const plan = computed(() => detail.value?.plan || {})
const prog = computed(() => detail.value?.progress || {})
const phases = computed(() => detail.value?.phases || [])
const suggestions = computed(() => progress.value?.suggestions || [])

const STATUS_TEXT = { pending: '未开始', active: '进行中', done: '已完成' }
</script>

<template>
  <div class="plan-mask" @click.self="emit('close')">
    <div class="plan-drawer" role="dialog" aria-label="计划详情">
      <header class="plan-head">
        <div>
          <h3>{{ detail?.project?.name || '计划详情' }}</h3>
          <p class="hint">{{ detail?.project?.summary || '正在加载…' }}</p>
        </div>
        <button type="button" class="g-btn--sm" @click="emit('close')">收起</button>
      </header>

      <p v-if="state === 'error'" class="hint pad">{{ note }}</p>
      <p v-else-if="state === 'loading'" class="hint pad">正在加载计划…</p>

      <template v-else>
        <div class="plan-meta">
          <div class="meta-item"><span>总周期</span><b>{{ plan.total_days || '—' }} 天</b></div>
          <div class="meta-item"><span>起止</span><b>{{ plan.start_date || '—' }} ~ {{ plan.end_date || '—' }}</b></div>
          <div class="meta-item"><span>阶段</span><b>{{ phases.length }} 个</b></div>
          <div class="meta-item"><span>任务</span><b>{{ prog.done }}/{{ prog.total }}</b></div>
        </div>

        <div class="plan-rate">
          <div class="rate-row">
            <b>整体完成率 {{ prog.rate }}%</b>
            <span class="hint">未完成 {{ prog.todo }} 项 · 逾期 {{ prog.overdue }} 项</span>
          </div>
          <div class="bar"><i :style="{ width: (prog.rate || 0) + '%' }"></i></div>
        </div>

        <p v-if="detail.current_phase" class="hint">
          当前阶段：<b>{{ detail.current_phase.name }}</b>
          （{{ detail.current_phase.done }}/{{ detail.current_phase.total }}）
          <template v-if="detail.next_phase">
            · 下一阶段：<b>{{ detail.next_phase.name }}</b>
            （{{ detail.next_phase.start_date || '未定' }} 开始）
          </template>
        </p>

        <section v-for="ph in phases" :key="ph.phase_id" class="phase"
                 :class="'is-' + ph.status">
          <header class="phase-head">
            <b>{{ ph.name }}</b>
            <em class="g-tag" :class="{ 'p-important': ph.status === 'active', 'p-normal': ph.status !== 'active' }">{{ STATUS_TEXT[ph.status] }}</em>
            <span class="hint">{{ ph.start_date || '—' }} ~ {{ ph.end_date || '—' }}</span>
            <span class="phase-rate">{{ ph.done }}/{{ ph.total }} · {{ ph.rate }}%</span>
          </header>
          <div class="bar sm"><i :style="{ width: (ph.rate || 0) + '%' }"></i></div>
          <p v-if="ph.objective" class="phase-line">目标：{{ ph.objective }}</p>
          <p v-if="ph.deliverable" class="phase-line">成果：{{ ph.deliverable }}</p>

          <ul class="task-list">
            <li v-for="t in ph.tasks" :key="t.id" :class="{ done: t.done }">
              <span class="tick-dot" :class="{ on: t.done }"></span>
              <span class="task-title">{{ t.title }}</span>
              <em v-if="t.due" class="g-tag" :class="{ 'p-urgent': t.overdue }">{{ t.overdue ? '逾期 ' : '' }}{{ t.due }}</em>
              <em class="g-tag" :class="'p-' + (t.priority === 2 ? 'urgent' : t.priority === 1 ? 'important' : 'normal')">
                {{ t.priority === 2 ? '紧急' : t.priority === 1 ? '重要' : '普通' }}
              </em>
            </li>
            <li v-if="!ph.tasks.length" class="hint">该阶段暂无任务。</li>
          </ul>
        </section>

        <p v-if="detail.unassigned && detail.unassigned.total" class="hint">
          另有 {{ detail.unassigned.total }} 条任务未归入阶段（不参与阶段完成率）。
        </p>

        <section v-if="suggestions.length" class="suggest">
          <h4>调整建议</h4>
          <ul>
            <li v-for="(s, i) in suggestions" :key="i" :class="'lv-' + s.level">
              {{ s.text }}
            </li>
          </ul>
          <p class="hint">建议仅供参考；修改截止日期需在对话中确认后执行。</p>
        </section>
      </template>
    </div>
  </div>
</template>

<style scoped>
.plan-mask { position: fixed; inset: 0; background: rgba(16,18,22,.28); z-index: 60; display: flex; justify-content: flex-end; }
.plan-drawer {
  width: min(560px, 92vw); height: 100%; overflow-y: auto; background: var(--surface, #fff);
  padding: 20px 22px 28px; box-shadow: -8px 0 32px rgba(16,18,22,.12); display: flex; flex-direction: column; gap: 14px;
}
.plan-head { display: flex; align-items: flex-start; justify-content: space-between; gap: 12px; }
.plan-head h3 { margin: 0 0 4px; font-size: 17px; }
.plan-head .hint { margin: 0; max-width: 400px; }
.pad { padding: 12px 0; }
.plan-meta { display: grid; grid-template-columns: repeat(2, 1fr); gap: 8px 14px; }
.meta-item { display: flex; flex-direction: column; gap: 2px; padding: 8px 10px; border-radius: 10px; background: var(--ai-bg, #f7f8fa); }
.meta-item span { font-size: 11.5px; color: var(--ink-2, #55555a); }
.meta-item b { font-size: 13px; }
.plan-rate { display: flex; flex-direction: column; gap: 6px; }
.rate-row { display: flex; align-items: baseline; justify-content: space-between; gap: 10px; font-size: 12.5px; }
.bar { height: 8px; border-radius: 999px; background: #edeef2; overflow: hidden; }
.bar.sm { height: 5px; margin: 6px 0 8px; }
.bar i { display: block; height: 100%; background: var(--accent, #0a84ff); border-radius: 999px; transition: width .3s ease; }
.phase { border: 1px solid #e8eaf0; border-radius: 12px; padding: 12px 14px; }
.phase.is-active { border-color: #cfe0ff; background: #fbfdff; }
.phase-head { display: flex; align-items: center; flex-wrap: wrap; gap: 8px; }
.phase-head b { font-size: 14px; }
.phase-rate { margin-left: auto; font-size: 12px; color: var(--ink-2, #55555a); }
.phase-line { margin: 4px 0 0; font-size: 12px; color: var(--ink-2, #55555a); line-height: 1.6; }
.task-list { list-style: none; margin: 8px 0 0; padding: 0; display: flex; flex-direction: column; gap: 6px; }
.task-list li { display: flex; align-items: center; gap: 8px; font-size: 12.5px; }
.task-title { flex: 1; min-width: 0; overflow-wrap: anywhere; }
.task-list li.done .task-title { color: var(--ink-2, #8a9099); text-decoration: line-through; }
.tick-dot { width: 12px; height: 12px; border-radius: 4px; border: 1.5px solid #cfd3dc; flex: none; }
.tick-dot.on { background: var(--accent, #0a84ff); border-color: var(--accent, #0a84ff); }
.suggest { border-top: 1px dashed #e8eaf0; padding-top: 12px; }
.suggest h4 { margin: 0 0 8px; font-size: 13px; }
.suggest ul { margin: 0; padding-left: 18px; display: flex; flex-direction: column; gap: 6px; font-size: 12.5px; line-height: 1.6; }
.suggest li.lv-high { color: #b42318; }
.suggest li.lv-medium { color: #8a5a00; }
.suggest li.lv-info { color: var(--ink-2, #55555a); }
</style>
