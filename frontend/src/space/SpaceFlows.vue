<template>
  <section class="fl-wrap">
    <header class="fl-head">
      <div>
        <h1 class="fl-title">工作流</h1>
        <p class="fl-sub">把待办巡检、周报提醒这类固定动作编成流程：顺序执行工具步骤或备注步骤，可手动跑，也可按间隔定时触发。</p>
      </div>
      <button data-plain class="fl-btn primary" :disabled="busy" @click="newFlow">新建流程</button>
    </header>

    <div class="fl-grid">
      <aside class="fl-list">
        <button v-for="f in flows" :key="f.id" data-plain class="fl-item" :class="{ on: sel === f.id }" @click="select(f)">
          <span class="fl-item-name">{{ f.name }}</span>
          <span class="fl-item-meta">{{ f.steps.length }} 步 · {{ f.stop_on_error ? '首败即停' : '跑完为止' }}</span>
        </button>
        <p v-if="!flows.length" class="fl-empty">还没有流程。点「新建流程」编第一个。</p>
      </aside>

      <div class="fl-main" v-if="sel">
        <label class="fl-field">
          <span>流程名</span>
          <input v-model="form.name" data-plain maxlength="60" placeholder="如：每日晨检" />
        </label>
        <label class="fl-check">
          <input type="checkbox" v-model="form.stop_on_error" />
          <span>某步失败即停止（否则继续跑完并标 partial）</span>
        </label>

        <ol class="fl-steps">
          <li v-for="(s, i) in form.steps" :key="i" class="fl-step">
            <div class="fl-step-head">
              <span class="fl-step-no">第 {{ i + 1 }} 步</span>
              <select v-model="s.kind" data-plain>
                <option value="tool">调用工具</option>
                <option value="note">写备注</option>
              </select>
              <select v-if="s.kind === 'tool'" v-model="s.tool_name" data-plain>
                <option value="">选择工具…</option>
                <option v-for="n in toolNames" :key="n" :value="n">{{ n }}</option>
              </select>
              <button data-plain class="fl-btn ghost" @click="removeStep(i)">删除</button>
            </div>
            <textarea v-if="s.kind === 'tool'" v-model="s._argsText" data-plain rows="2"
                      placeholder='参数 JSON，如 {"project_id": 3}；留空为 {}'></textarea>
            <textarea v-else v-model="s.note" data-plain rows="2" placeholder="运行历史里记录的一段文字"></textarea>
          </li>
        </ol>
        <button data-plain class="fl-btn ghost" :disabled="form.steps.length >= 20" @click="addStep">+ 加一步</button>

        <div class="fl-actions">
          <button data-plain class="fl-btn primary" :disabled="busy" @click="saveFlow">保存流程</button>
          <button data-plain class="fl-btn" :disabled="busy || !sel" @click="runNow">立即运行</button>
          <span v-if="note" class="fl-note">{{ note }}</span>
        </div>

        <div class="fl-sched">
          <h2>定时触发</h2>
          <div class="fl-sched-row" v-if="sched">
            <label>间隔（分钟）<input v-model.number="schedInterval" data-plain type="number" min="1" max="43200" /></label>
            <label class="fl-check"><input type="checkbox" v-model="schedEnabled" /><span>启用</span></label>
            <button data-plain class="fl-btn" :disabled="busy" @click="saveSched">保存调度</button>
            <button data-plain class="fl-btn ghost" :disabled="busy" @click="delSched">移除</button>
            <span class="fl-meta">下次：{{ sched.next_run_at || '—' }} · 上次：{{ sched.last_run_at || '—' }}{{ sched.last_status ? '（' + sched.last_status + '）' : '' }}</span>
          </div>
          <p v-else class="fl-meta">该流程还没设调度。</p>
        </div>

        <div class="fl-runs">
          <h2>运行历史</h2>
          <div v-for="r in runs" :key="r.id" class="fl-run">
            <span class="fl-run-time">{{ r.created_at }}</span>
            <span class="fl-run-trig">{{ r.trigger === 'schedule' ? '定时' : '手动' }}</span>
            <span class="fl-run-status" :class="r.status">{{ r.status }}</span>
            <span class="fl-run-detail">{{ stepSummary(r.steps) }}</span>
          </div>
          <p v-if="!runs.length" class="fl-meta">暂无运行记录。</p>
        </div>
      </div>
      <div class="fl-main" v-else>
        <p class="fl-empty">左侧选一个流程，或新建一个。</p>
      </div>
    </div>
  </section>
</template>

<script setup>
import { onMounted, ref } from 'vue'
import { api, asList, errOf } from '../api/client'

const flows = ref([])
const sel = ref(null)
const form = ref({ name: '', stop_on_error: true, steps: [] })
const toolNames = ref([])
const runs = ref([])
const sched = ref(null)
const schedInterval = ref(60)
const schedEnabled = ref(true)
const busy = ref(false)
const note = ref('')

async function load() {
  const r = await api('/api/space/ai/flows')
  if (r.ok) {
    flows.value = asList(r.data)
    if (sel.value && !flows.value.some(f => f.id === sel.value)) sel.value = flows.value[0]?.id ?? null
    if (!sel.value && flows.value.length) select(flows.value[0])
    const rr = await api('/api/space/ai/flows/runs?limit=30')
    if (rr.ok) runs.value = asList(rr.data)
    const ss = await api('/api/space/ai/flows/schedules')
    if (ss.ok) {
      const all = asList(ss.data)
      sched.value = all.find(s => s.flow_id === sel.value) ?? null
    }
  }
  const t = await api('/api/space/ai/personas/tools')
  if (t.ok) toolNames.value = Array.isArray(t.data) ? t.data : asList(t.data)
}

function select(f) {
  sel.value = f.id
  form.value = { name: f.name, stop_on_error: f.stop_on_error,
    steps: f.steps.map(s => ({ ...s, _argsText: s.kind === 'tool' ? JSON.stringify(s.args || {}, null, 2) : '' })) }
  loadSched()
}

async function loadSched() {
  const ss = await api('/api/space/ai/flows/schedules')
  if (ss.ok) {
    const row = asList(ss.data).find(x => x.flow_id === sel.value) ?? null
    sched.value = row
    if (row) { schedInterval.value = row.interval_minutes; schedEnabled.value = row.enabled }
  }
}

function newFlow() {
  sel.value = -1
  form.value = { name: '', stop_on_error: true, steps: [{ kind: 'tool', tool_name: '', _argsText: '{}' }] }
  sched.value = null
}

function addStep() { form.value.steps.push({ kind: 'tool', tool_name: '', _argsText: '{}' }) }
function removeStep(i) { form.value.steps.splice(i, 1) }

function stepsPayload() {
  return form.value.steps.map(s => {
    if (s.kind === 'tool') {
      let args = {}
      const txt = (s._argsText || '').trim()
      if (txt) args = JSON.parse(txt)
      return { kind: 'tool', tool_name: s.tool_name, args }
    }
    return { kind: 'note', note: s.note }
  })
}

async function saveFlow() {
  busy.value = true
  note.value = ''
  try {
    const payload = { name: form.value.name, steps: stepsPayload(), stop_on_error: form.value.stop_on_error }
    const r = sel.value > 0 ? await api('/api/space/ai/flows/' + sel.value, { method: 'PUT', body: JSON.stringify(payload) })
      : await api('/api/space/ai/flows', { method: 'POST', body: JSON.stringify(payload) })
    if (r.ok) {
      sel.value = r.data.item.id
      note.value = '已保存'
      await load()
    } else note.value = errOf(r.data, '保存失败')
  } catch (e) { note.value = '参数 JSON 不合法：' + e.message }
  busy.value = false
}

async function runNow() {
  busy.value = true
  note.value = ''
  const r = await api('/api/space/ai/flows/' + sel.value + '/run', { method: 'POST' })
  if (r.ok) note.value = '运行完成：' + r.data.item.status
  else note.value = errOf(r.data, '运行失败')
  busy.value = false
  const rr = await api('/api/space/ai/flows/runs?limit=30')
  if (rr.ok) runs.value = asList(rr.data)
  await loadSched()
}

async function saveSched() {
  busy.value = true
  const r = await api('/api/space/ai/flows/schedules/' + sel.value, {
    method: 'PUT', body: JSON.stringify({ interval_minutes: schedInterval.value, enabled: schedEnabled.value })
  })
  note.value = r.ok ? '调度已保存' : errOf(r.data, '调度保存失败')
  busy.value = false
  await loadSched()
}

async function delSched() {
  busy.value = true
  await api('/api/space/ai/flows/schedules/' + sel.value, { method: 'DELETE' })
  note.value = '调度已移除'
  busy.value = false
  sched.value = null
}

function stepSummary(steps) {
  return steps.map(s => (s.ok ? '✓' : s.skipped ? '–' : '✗') + (s.tool_name || '备注')).join(' → ')
}

onMounted(load)
</script>

<style scoped>
.fl-wrap { display: flex; flex-direction: column; gap: 14px; }
.fl-head { display: flex; align-items: flex-start; justify-content: space-between; gap: 12px; }
.fl-title { font-size: 22px; font-weight: 700; color: #e8eefc; margin: 0; }
.fl-sub { margin: 6px 0 0; font-size: 13px; color: rgba(232, 238, 252, 0.62); max-width: 640px; }
.fl-grid { display: grid; grid-template-columns: 240px 1fr; gap: 14px; align-items: start; }
.fl-list, .fl-main { background: linear-gradient(180deg, rgba(30, 36, 52, 0.5), rgba(15, 21, 34, 0.42));
  border: 1px solid rgba(255, 255, 255, 0.1); border-radius: 14px; padding: 12px; backdrop-filter: blur(10px) saturate(1.4); }
.fl-list { display: flex; flex-direction: column; gap: 8px; }
.fl-item { display: flex; flex-direction: column; gap: 2px; text-align: left; padding: 8px 10px; border-radius: 10px;
  border: 1px solid rgba(255, 255, 255, 0.08); background: rgba(255, 255, 255, 0.04); color: #e8eefc; cursor: pointer; }
.fl-item.on { background: rgba(255, 255, 255, 0.14); border-color: rgba(255, 255, 255, 0.3); }
.fl-item-name { font-size: 14px; font-weight: 600; }
.fl-item-meta { font-size: 11px; color: rgba(232, 238, 252, 0.55); }
.fl-empty { font-size: 13px; color: rgba(232, 238, 252, 0.5); margin: 4px 0; }
.fl-field { display: flex; flex-direction: column; gap: 6px; font-size: 12px; color: rgba(232, 238, 252, 0.7); }
.fl-field input, .fl-step textarea, .fl-step select, .fl-sched-row input { background: rgba(10, 14, 22, 0.6);
  border: 1px solid rgba(255, 255, 255, 0.12); border-radius: 8px; color: #e8eefc; padding: 7px 9px; font-size: 13px; }
.fl-check { display: flex; align-items: center; gap: 6px; font-size: 12px; color: rgba(232, 238, 252, 0.7); margin: 8px 0; }
.fl-steps { list-style: none; margin: 8px 0; padding: 0; display: flex; flex-direction: column; gap: 10px; }
.fl-step { border: 1px solid rgba(255, 255, 255, 0.08); border-radius: 10px; padding: 8px; display: flex; flex-direction: column; gap: 6px; }
.fl-step-head { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.fl-step-no { font-size: 12px; color: rgba(232, 238, 252, 0.6); }
.fl-step textarea { width: 100%; box-sizing: border-box; font-family: ui-monospace, monospace; font-size: 12px; }
.fl-actions { display: flex; align-items: center; gap: 8px; margin: 10px 0; }
.fl-btn { padding: 7px 14px; border-radius: 9px; border: 1px solid rgba(255, 255, 255, 0.16); cursor: pointer;
  background: linear-gradient(180deg, rgba(255, 255, 255, 0.14), rgba(255, 255, 255, 0.05)); color: rgba(226, 236, 250, 0.82); font-size: 13px; }
.fl-btn.primary { background: linear-gradient(180deg, rgba(120, 160, 255, 0.35), rgba(90, 120, 220, 0.22)); border-color: rgba(140, 170, 255, 0.4); color: #eaf1ff; }
.fl-btn.ghost { background: transparent; }
.fl-btn:disabled { opacity: 0.5; cursor: default; }
.fl-note { font-size: 12px; color: rgba(160, 220, 170, 0.9); }
.fl-sched, .fl-runs { border-top: 1px solid rgba(255, 255, 255, 0.08); margin-top: 12px; padding-top: 10px; }
.fl-sched h2, .fl-runs h2 { font-size: 14px; color: #e8eefc; margin: 0 0 8px; }
.fl-sched-row { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; font-size: 12px; color: rgba(232, 238, 252, 0.7); }
.fl-sched-row input { width: 90px; }
.fl-meta { font-size: 11px; color: rgba(232, 238, 252, 0.5); }
.fl-run { display: flex; gap: 8px; align-items: baseline; font-size: 12px; padding: 4px 0; border-bottom: 1px dashed rgba(255, 255, 255, 0.06); }
.fl-run-time { color: rgba(232, 238, 252, 0.55); }
.fl-run-trig { color: rgba(232, 238, 252, 0.45); }
.fl-run-status.ok { color: rgba(140, 220, 160, 0.9); }
.fl-run-status.failed { color: rgba(255, 120, 120, 0.9); }
.fl-run-status.partial { color: rgba(255, 200, 120, 0.9); }
.fl-run-detail { color: rgba(232, 238, 252, 0.65); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
</style>
