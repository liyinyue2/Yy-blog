<script setup>
/**
 * 计划详情抽屉 —— 阶段、任务、进度、风险预警、调整方案
 *
 * 数据纪律：
 * - 进度、差异、风险全部来自后端现算（todos.done / due / 阶段日期），前端不做估算；
 * - 调整方案是「草稿」：生成时不改任何业务数据，只有点「确认应用」才落库；
 * - 应用后重新拉取详情，看到的是数据库真实值，不做乐观更新。
 */
import { ref, computed, watch } from 'vue'
import { api, errOf } from '../../api/client'
import KnowledgeLinks from '../../space/KnowledgeLinks.vue'
import GlassButton from '../../components/vue-bits/GlassButton.vue'

const props = defineProps({ projectId: { type: Number, default: 0 } })
const emit = defineEmits(['close'])

const detail = ref(null)
const progress = ref(null)
const analysis = ref(null)
const pendingAdj = ref(null)
const lastRun = ref(null)
const kind = ref('reschedule')
const state = ref('loading')
const note = ref('')
const busy = ref(false)
const msg = ref('')
const knowledgeTodo = ref(0)   // 任务旁「相关知识」入口：复用 KnowledgeLinks 面板

const base = computed(() => `/api/space/plans/${props.projectId}`)
const KINDS = [
  { value: 'reschedule', label: '顺延', hint: '按偏差把逾期任务与超期阶段整体后移' },
  { value: 'split', label: '拆分', hint: '把一条大任务拆成 2-3 条子任务' },
  { value: 'rebalance', label: '重排日期', hint: '按剩余天数重新铺开未完成任务，总数不变' },
  { value: 'reprioritize', label: '调优先级', hint: '按截止顺序重排优先级，不改日期' },
]

const load = async (silent = false) => {
  if (!props.projectId) return
  if (!silent) state.value = 'loading'
  note.value = ''
  const [d, p, a, adj] = await Promise.all([
    api(base.value),
    api(`${base.value}/progress`),
    api(`${base.value}/analysis`),
    api(`${base.value}/adjustments?limit=5`),
  ])
  if (!d.ok) { state.value = 'error'; note.value = errOf(d.data, '该项目还没有分阶段计划'); return }
  detail.value = d.data
  progress.value = p.ok ? p.data : null
  analysis.value = a.ok ? a.data : null
  const items = adj.ok ? (adj.data.items || []) : []
  pendingAdj.value = items.find(x => x.status === 'proposed') || null
  lastRun.value = items.find(x => ['succeeded', 'partial', 'failed'].includes(x.status)) || null
  state.value = 'ok'
}
watch(() => props.projectId, () => load(), { immediate: true })

const plan = computed(() => detail.value?.plan || {})
const prog = computed(() => detail.value?.progress || {})
const phases = computed(() => detail.value?.phases || [])
const suggestions = computed(() => progress.value?.suggestions || [])
const gaps = computed(() => analysis.value?.gaps || [])
const LEVEL_TEXT = { high: '高风险', medium: '需关注', info: '提示' }

const STATUS_TEXT = { pending: '未开始', active: '进行中', done: '已完成' }

const flash = text => { msg.value = text; setTimeout(() => { if (msg.value === text) msg.value = '' }, 4000) }

// 详情页直接操作：勾选任务 + 阶段批量调期（S3 增量5，销账功能清单已知限制）
const phaseDue = ref({})   // 阶段 id → 统一截止日（批量设为）

const toggleTask = async t => {
  if (busy.value) return
  busy.value = true
  const r = await api(`${base.value}/tasks/${t.id}/toggle`, { method: 'POST', body: JSON.stringify({ done: !t.done }) })
  busy.value = false
  if (!r.ok) { flash(errOf(r.data, '操作失败')); return }
  flash(t.done ? '已取消勾选' : '已勾选')
  await load(true)
}
const shiftPhase = async (ph, days) => {
  if (busy.value) return
  busy.value = true
  const r = await api(`${base.value}/phases/${ph.phase_id}/reschedule`, { method: 'POST', body: JSON.stringify({ mode: 'shift', days }) })
  busy.value = false
  if (!r.ok) { flash(errOf(r.data, '调整失败')); return }
  flash(`${days > 0 ? '顺延' : '提前'} ${Math.abs(days)} 天：改 ${r.data.updated} 条，跳过 ${r.data.skipped} 条（已完成/无截止日不动）`)
  await load(true)
}
const setPhaseDue = async ph => {
  const due = phaseDue.value[ph.phase_id]
  if (!due) { flash('先选一个截止日'); return }
  if (busy.value) return
  busy.value = true
  const r = await api(`${base.value}/phases/${ph.phase_id}/reschedule`, { method: 'POST', body: JSON.stringify({ mode: 'set', due }) })
  busy.value = false
  if (!r.ok) { flash(errOf(r.data, '调整失败')); return }
  flash(`截止日已设为 ${due}：改 ${r.data.updated} 条`)
  phaseDue.value[ph.phase_id] = ''
  await load(true)
}

const PRIORITY_TEXT = { 0: '普通', 1: '重要', 2: '紧急' }
const RUN_TEXT = { succeeded: '全部成功', partial: '部分成功', failed: '执行失败' }

const beforeText = t => {
  if (t.before?.priority !== undefined) return PRIORITY_TEXT[t.before.priority] ?? t.before.priority
  return t.before?.due || '—'
}
const afterText = t => {
  if (t.after?.priority !== undefined) return PRIORITY_TEXT[t.after.priority] ?? t.after.priority
  if (t.after?.children) {
    return t.after.children.map(c => `${c.title}（${c.due}）`).join('；')
  }
  return t.after?.due || '—'
}

const propose = async () => {
  busy.value = true; msg.value = ''
  const r = await api(`${base.value}/adjustments`, {
    method: 'POST', body: JSON.stringify({ kind: kind.value }),
  })
  busy.value = false
  if (!r.ok) { flash(errOf(r.data, '生成失败：当前可能没有需要调整的差异')); return }
  await load(true)
  flash(`已生成「${KINDS.find(k => k.value === kind.value)?.label || kind.value}」方案，确认后才会修改数据`)
}

const applyAdj = async () => {
  if (!pendingAdj.value) return
  busy.value = true
  const r = await api(`${base.value}/adjustments/${pendingAdj.value.id}/apply`, { method: 'POST' })
  busy.value = false
  if (!r.ok) { flash(errOf(r.data, '应用失败，请重新生成方案')); return }
  const c = r.data?.counts || {}
  await load(true)
  flash(r.data.status === 'succeeded'
    ? `已应用：${c.todos || 0} 条任务、${c.phases || 0} 个阶段`
    : `${RUN_TEXT[r.data.status] || r.data.status}：成功 ${c.ok || 0} 条、失败 ${c.failed || 0} 条`)
}

const retryAdj = async () => {
  const target = pendingAdj.value || lastRun.value
  if (!target) return
  busy.value = true
  const r = await api(`${base.value}/adjustments/${target.id}/retry`, { method: 'POST' })
  busy.value = false
  if (!r.ok) { flash(errOf(r.data, '重试失败')); return }
  const c = r.data?.counts || {}
  await load(true)
  flash(`重试完成：${RUN_TEXT[r.data.status] || r.data.status}（成功 ${c.ok || 0} / 失败 ${c.failed || 0}）`)
}

const rejectAdj = async () => {
  if (!pendingAdj.value) return
  busy.value = true
  const r = await api(`${base.value}/adjustments/${pendingAdj.value.id}/reject`, { method: 'POST' })
  busy.value = false
  if (!r.ok) { flash(errOf(r.data, '操作失败')); return }
  pendingAdj.value = null
  flash('已忽略该方案，数据未变')
}

const dismiss = async (alertId) => {
  const r = await api(`/api/space/plans/alerts/${alertId}/dismiss`, { method: 'POST' })
  if (r.ok) analysis.value = { ...analysis.value, gaps: gaps.value }
}
</script>

<template>
  <div class="plan-mask" @click.self="emit('close')">
    <div class="plan-drawer" role="dialog" aria-label="计划详情">
      <header class="plan-head">
        <div>
          <h3>{{ detail?.project?.name || '计划详情' }}</h3>
          <p class="hint">{{ detail?.project?.summary || '正在加载…' }}</p>
        </div>
        <GlassButton class="plan-collapse" plain :width="52" :height="28" :radius="9" @click="emit('close')">收起</GlassButton>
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

        <!-- 风险预警：全部由后端差异分析得出 -->
        <section class="block risk">
          <header class="block-head">
            <h4>风险预警</h4>
            <span v-if="analysis?.summary" class="hint">
              按时间应完成 {{ analysis.expected_rate ?? '—' }}%
              <template v-if="analysis.lag_points"> · 落后 {{ analysis.lag_points }} 个百分点</template>
            </span>
          </header>
          <ul v-if="gaps.length" class="gap-list">
            <li v-for="g in gaps" :key="g.kind" :class="'lv-' + g.level">
              <div class="gap-top">
                <em class="g-tag" :class="'p-' + (g.level === 'high' ? 'urgent' : 'important')">
                  {{ LEVEL_TEXT[g.level] || g.level }}
                </em>
                <b>{{ g.title }}</b>
              </div>
              <p>{{ g.detail }}</p>
            </li>
          </ul>
          <p v-else class="hint">未检测到逾期或进度异常。</p>
        </section>

        <!-- 调整方案：草稿 → 确认 → 落库（逐条执行，失败可重试） -->
        <section class="block adjust">
          <header class="block-head">
            <h4>调整方案</h4>
            <span class="hint">{{ (KINDS.find(k => k.value === kind) || {}).hint }}</span>
          </header>

          <div class="kind-row">
            <button v-for="k in KINDS" :key="k.value" type="button" class="kind-chip"
                    :class="{ on: kind === k.value }" :disabled="busy" @click="kind = k.value">
              {{ k.label }}
            </button>
          </div>

          <p v-if="!pendingAdj" class="hint">
            生成的是<b>草稿</b>，业务数据不变；点「确认应用」才落库，应用前逐条校验是否被改动。
          </p>

          <div v-if="!pendingAdj" class="adj-actions">
            <GlassButton class="plan-propose" plain :width="88" :height="28" :radius="9"
                         :disabled="busy || (kind === 'reschedule' && !gaps.length)"
                         @click="propose">生成方案</GlassButton>
            <span v-if="kind === 'reschedule' && !gaps.length" class="hint">当前无差异，无需顺延</span>
          </div>

          <template v-else>
            <p class="adj-title">{{ pendingAdj.title }}</p>
            <p class="hint">{{ pendingAdj.reason }}</p>
            <table class="diff">
              <thead><tr><th>对象</th><th>当前</th><th>调整后</th></tr></thead>
              <tbody>
                <tr v-for="t in pendingAdj.diff.todos" :key="'t' + t.id">
                  <td class="cell-name">{{ t.title }}</td>
                  <td>{{ beforeText(t) }}</td>
                  <td class="after">{{ afterText(t) }}</td>
                </tr>
                <tr v-for="ph in pendingAdj.diff.phases" :key="'p' + ph.id">
                  <td class="cell-name">阶段：{{ ph.name }}</td>
                  <td>{{ ph.before.end_date || '—' }}</td>
                  <td class="after">{{ ph.after.end_date }}</td>
                </tr>
              </tbody>
            </table>
            <div class="adj-actions">
              <GlassButton class="plan-apply" plain :width="88" :height="28" :radius="9" :disabled="busy"
                            @click="applyAdj">确认应用</GlassButton>
              <GlassButton class="plan-ignore" plain :width="52" :height="28" :radius="9" :disabled="busy" @click="rejectAdj">忽略</GlassButton>
              <span class="hint">
                有效期至 {{ pendingAdj.expires_at || '—' }}，过期后需重新生成
              </span>
            </div>
          </template>

          <!-- 上次执行结果：失败条目单列，可只重试失败项 -->
          <div v-if="lastRun && !pendingAdj" class="run-box" :class="'run-' + lastRun.status">
            <div class="run-head">
              <b>{{ RUN_TEXT[lastRun.status] || lastRun.status }}</b>
              <span class="hint">
                {{ lastRun.title }}
                <template v-if="lastRun.counts && lastRun.counts.total">
                  · 成功 {{ lastRun.counts.ok || 0 }} / {{ lastRun.counts.total }} 条
                </template>
              </span>
            </div>
            <ul v-if="lastRun.failed_items && lastRun.failed_items.length" class="fail-list">
              <li v-for="f in lastRun.failed_items" :key="'f' + f.id">
                <b>#{{ f.id }}</b> {{ f.error || '未执行' }}
              </li>
            </ul>
            <div v-if="lastRun.can_retry" class="adj-actions">
              <GlassButton class="plan-retry" plain :width="148" :height="28" :radius="9" :disabled="busy" @click="retryAdj">
                重试失败项（{{ lastRun.failed_items.length }} 条）
              </GlassButton>
              <span class="hint">只重跑失败条目，已成功的不会重复执行</span>
            </div>
          </div>
        </section>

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
            <span class="phase-ops">
              <button type="button" data-plain class="ph-op" title="本阶段未完成任务截止日 +1 天" :disabled="busy" @click="shiftPhase(ph, 1)">+1天</button>
              <button type="button" data-plain class="ph-op" title="本阶段未完成任务截止日 -1 天" :disabled="busy" @click="shiftPhase(ph, -1)">-1天</button>
              <input type="date" class="ph-due" v-model="phaseDue[ph.phase_id]" title="选择统一截止日">
              <button type="button" data-plain class="ph-op" title="本阶段未完成任务截止日统一设为所选日期" :disabled="busy" @click="setPhaseDue(ph)">设为</button>
            </span>
          </header>
          <div class="bar sm"><i :style="{ width: (ph.rate || 0) + '%' }"></i></div>
          <p v-if="ph.objective" class="phase-line">目标：{{ ph.objective }}</p>
          <p v-if="ph.deliverable" class="phase-line">成果：{{ ph.deliverable }}</p>

          <ul class="task-list">
            <li v-for="t in ph.tasks" :key="t.id" :class="{ done: t.done }">
              <button type="button" data-plain class="tick-dot" :class="{ on: t.done }"
                      :title="t.done ? '取消勾选' : '勾选完成'" :disabled="busy" @click.stop="toggleTask(t)"></button>
              <span class="task-title">{{ t.title }}</span>
              <em v-if="t.due" class="g-tag" :class="{ 'p-urgent': t.overdue }">{{ t.overdue ? '逾期 ' : '' }}{{ t.due }}</em>
              <em class="g-tag" :class="'p-' + (t.priority === 2 ? 'urgent' : t.priority === 1 ? 'important' : 'normal')">
                {{ t.priority === 2 ? '紧急' : t.priority === 1 ? '重要' : '普通' }}
              </em>
              <button type="button" class="task-know" title="查看这条任务的相关笔记"
                      @click.stop="knowledgeTodo = t.id">相关知识</button>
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
          <p class="hint">建议仅供参考；修改截止日期需生成方案并确认后执行。</p>
        </section>

        <p v-if="msg" class="toast">{{ msg }}</p>
      </template>

      <!-- 复用知识关联面板：只加入口，不重做抽屉布局 -->
      <KnowledgeLinks v-if="knowledgeTodo" embedded scope="todo"
                      :scope-id="knowledgeTodo" @close="knowledgeTodo = 0" />
    </div>
  </div>
</template>

<style scoped>
.plan-mask { position: fixed; inset: 0; background: rgba(16,18,22,.28); z-index: 60; display: flex; justify-content: flex-end; }
.plan-drawer {
  position: relative;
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
.bar i { display: block; height: 100%; background: var(--accent, #6a8ce0); border-radius: 999px; transition: width .3s ease; }

.block { border: 1px solid #e8eaf0; border-radius: 12px; padding: 12px 14px; display: flex; flex-direction: column; gap: 8px; }
.block-head { display: flex; align-items: center; justify-content: space-between; gap: 10px; }
.block-head h4 { margin: 0; font-size: 13px; }
.gap-list { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: 8px; }
.gap-list li { border-left: 2px solid #e8eaf0; padding-left: 10px; }
.gap-list li.lv-high { border-left-color: #e5484d; }
.gap-list li.lv-medium { border-left-color: #d9a300; }
.gap-top { display: flex; align-items: center; gap: 8px; }
.gap-top b { font-size: 12.5px; }
.gap-list p { margin: 4px 0 0; font-size: 11.5px; line-height: 1.6; color: var(--ink-2, #55555a); }

.adjust .adj-title { margin: 0; font-size: 12.5px; font-weight: 600; }
.kind-row { display: flex; gap: 6px; flex-wrap: wrap; }
.kind-chip {
  font: inherit; font-size: 11.5px; padding: 3px 10px; border-radius: 999px; cursor: pointer;
  border: 1px solid #e2e5ec; background: #fff; color: var(--ink-2, #6b7280);
}
.kind-chip.on { border-color: #0a6cd6; color: #0a6cd6; background: #f2f8ff; }
.kind-chip:disabled { opacity: .55; cursor: default; }
.run-box { border-radius: 10px; padding: 9px 11px; background: var(--ai-bg, #f7f8fa); display: flex; flex-direction: column; gap: 6px; }
.run-box.run-partial { background: #fffbf2; border: 1px solid #f4e2c0; }
.run-box.run-failed { background: #fff7f7; border: 1px solid #f1c7c8; }
.run-head { display: flex; align-items: baseline; gap: 8px; flex-wrap: wrap; font-size: 12px; }
.fail-list { margin: 0; padding-left: 16px; font-size: 11.5px; color: #8a4a4a; display: flex; flex-direction: column; gap: 3px; }
.diff { width: 100%; border-collapse: collapse; font-size: 11.5px; }
.diff th { text-align: left; font-weight: 500; color: var(--ink-2, #8a9099); padding: 4px 6px; border-bottom: 1px solid #e8eaf0; }
.diff td { padding: 5px 6px; border-bottom: 1px solid #f2f3f6; }
.cell-name { max-width: 210px; overflow-wrap: anywhere; }
.diff .after { color: #0a6cd6; font-variant-numeric: tabular-nums; }
.adj-actions { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
/* vue-bits GlassButton 迁移（2026-12-08）：旧 .g-btn--sm.is-primary 深底规则随类名移除而废弃（已删）；
   抽屉是浅色主题，主操作墨色用抽屉自己的深色 #20242c（而非暗色页面配方的 #dbe7ff，白底上不可读） */
.plan-propose :deep(.gs-btn),
.plan-apply :deep(.gs-btn) { color: #20242c; font-weight: 500; }

.phase { border: 1px solid #e8eaf0; border-radius: 12px; padding: 12px 14px; }
.phase.is-active { border-color: #cfe0ff; background: #fbfdff; }
.phase-head { display: flex; align-items: center; flex-wrap: wrap; gap: 8px; }
.phase-head b { font-size: 14px; }
.phase-rate { margin-left: auto; font-size: 12px; color: var(--ink-2, #55555a); }
.phase-line { margin: 4px 0 0; font-size: 12px; color: var(--ink-2, #55555a); line-height: 1.6; }
.task-list { list-style: none; margin: 8px 0 0; padding: 0; display: flex; flex-direction: column; gap: 6px; }
.task-list li { display: flex; align-items: center; gap: 8px; font-size: 12.5px; }
.task-title { flex: 1; min-width: 0; overflow-wrap: anywhere; }
.task-know {
  flex: none; padding: 1px 7px; border: 1px solid #e8eaf0; border-radius: 999px;
  background: transparent; color: var(--accent, #6a8ce0); font-size: 10.5px; cursor: pointer;
}
.task-know:hover { border-color: var(--accent, #6a8ce0); }
.task-list li.done .task-title { color: var(--ink-2, #8a9099); text-decoration: line-through; }
.tick-dot { width: 12px; height: 12px; border-radius: 4px; border: 1.5px solid #cfd3dc; flex: none; padding: 0; background: transparent; cursor: pointer; }
.phase-ops { display: flex; align-items: center; gap: 4px; }
.ph-op { padding: 2px 7px; border-radius: 7px; border: 1px solid #dfe2ea; background: #fff; font-size: 11.5px; color: var(--ink-2, #55555a); cursor: pointer; }
.ph-op:hover { border-color: var(--accent, #6a8ce0); color: var(--accent, #6a8ce0); }
.ph-op:disabled { opacity: .5; cursor: default; }
.ph-due { height: 24px; border: 1px solid #dfe2ea; border-radius: 7px; background: #fff; font-size: 11.5px; padding: 0 4px; color: var(--ink-2, #55555a); }
.tick-dot.on { background: var(--accent, #6a8ce0); border-color: var(--accent, #6a8ce0); }
.suggest { border-top: 1px dashed #e8eaf0; padding-top: 12px; }
.suggest h4 { margin: 0 0 8px; font-size: 13px; }
.suggest ul { margin: 0; padding-left: 18px; display: flex; flex-direction: column; gap: 6px; font-size: 12.5px; line-height: 1.6; }
.suggest li.lv-high { color: #b42318; }
.suggest li.lv-medium { color: #8a5a00; }
.suggest li.lv-info { color: var(--ink-2, #55555a); }
.toast { margin: 0; padding: 8px 12px; border-radius: 10px; background: #f2f5fb; font-size: 12px; color: #20242c; }
</style>
