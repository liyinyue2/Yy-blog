<script setup>
/* 日程（S3 增量2，2026-12-10）：月视图 + 日面板 + 重复规则。
   重复展开在服务端（app/modules/calendar/service.py）完成，本组件只渲染
   月端点返回的 occurrence 列表，避免前后端两套日历算法漂移。 */
import { computed, onMounted, ref } from 'vue'
import { api, asList, errOf } from '../api/client'
import DataState from '../components/ui/DataState.vue'
import GlassButton from '../components/vue-bits/GlassButton.vue'

const WEEK = ['一', '二', '三', '四', '五', '六', '日']
const RULES = [['none', '不重复'], ['daily', '每天'], ['weekly', '每周'], ['monthly', '每月']]

const boot = new Date()
const pad = n => String(n).padStart(2, '0')
const todayIso = `${boot.getFullYear()}-${pad(boot.getMonth() + 1)}-${pad(boot.getDate())}`
const month = ref(todayIso.slice(0, 7))
const selected = ref(todayIso)
const items = ref([])
const state = ref('loading')
const saving = ref(false)
const editingId = ref(0)
const blank = () => ({ title: '', start_time: '', end_time: '', place: '', repeat_rule: 'none', repeat_until: '' })
const form = ref(blank())

const cells = computed(() => {
  const [y, m] = month.value.split('-').map(Number)
  const first = new Date(y, m - 1, 1)
  const offset = (first.getDay() + 6) % 7
  const out = []
  for (let i = 0; i < 42; i += 1) {
    const d = new Date(y, m - 1, i - offset + 1)
    out.push({ iso: `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`, day: d.getDate(), inMonth: d.getMonth() === m - 1 })
  }
  return out
})

const byDay = computed(() => {
  const map = new Map()
  for (const it of items.value) {
    if (!map.has(it.occurrence)) map.set(it.occurrence, [])
    map.get(it.occurrence).push(it)
  }
  return map
})

const dayItems = computed(() => byDay.value.get(selected.value) || [])

async function load() {
  state.value = 'loading'
  const r = await api(`/api/calendar/events?month=${month.value}`)
  if (!r.ok) { state.value = 'error'; return }
  items.value = asList(r.data.items)
  // 空月也要保留月网格与日面板（点日期是添加日程的唯一入口），
  // 空态提示放在日面板内，不用 DataState 整体门控内容。
  state.value = 'ok'
}

function shift(delta) {
  const [y, m] = month.value.split('-').map(Number)
  const d = new Date(y, m - 1 + delta, 1)
  month.value = `${d.getFullYear()}-${pad(d.getMonth() + 1)}`
  load()
}

function goToday() {
  month.value = todayIso.slice(0, 7)
  selected.value = todayIso
  load()
}

function pickDay(iso) {
  selected.value = iso
  editingId.value = 0
  form.value = blank()
}

function edit(it) {
  editingId.value = it.id
  form.value = { title: it.title, start_time: it.start_time, end_time: it.end_time, place: it.place, repeat_rule: it.repeat_rule, repeat_until: it.repeat_until }
}

async function save() {
  if (!form.value.title.trim()) return
  saving.value = true
  const body = { ...form.value, title: form.value.title.trim() }
  const r = editingId.value
    ? await api(`/api/calendar/events/${editingId.value}`, { method: 'PUT', body: JSON.stringify(body) })
    : await api('/api/calendar/events', { method: 'POST', body: JSON.stringify(body) })
  saving.value = false
  if (!r.ok) { state.value = 'error'; return }
  editingId.value = 0
  form.value = blank()
  load()
}

async function remove(it) {
  const r = await api(`/api/calendar/events/${it.id}`, { method: 'DELETE' })
  if (!r.ok) { state.value = 'error'; return }
  if (editingId.value === it.id) { editingId.value = 0; form.value = blank() }
  load()
}

onMounted(load)
</script>

<template>
  <section class="cal-page">
    <header class="cal-head">
      <div>
        <h1>日程</h1>
        <p class="cal-sub">月视图按服务端展开的重复 occurrence 渲染；点日期在右侧维护事件。</p>
      </div>
      <div class="cal-nav">
        <GlassButton width="34" height="30" :radius="10" plain aria-label="上个月" @click="shift(-1)">‹</GlassButton>
        <span class="cal-month">{{ month }}</span>
        <GlassButton width="34" height="30" :radius="10" plain aria-label="下个月" @click="shift(1)">›</GlassButton>
        <GlassButton width="52" height="30" :radius="10" plain @click="goToday">今天</GlassButton>
      </div>
    </header>

    <DataState :state="state" empty-text="本月还没有日程，点日期添加。">
      <div class="cal-body">
        <div class="cal-grid">
          <div v-for="w in WEEK" :key="w" class="cal-week">{{ w }}</div>
          <button v-for="c in cells" :key="c.iso" type="button"
                  class="cal-cell" data-plain :class="{ out: !c.inMonth, today: c.iso === todayIso, on: c.iso === selected }"
                  @click="pickDay(c.iso)">
            <span class="cal-daynum">{{ c.day }}</span>
            <span class="cal-chips">
              <span v-for="it in (byDay.get(c.iso) || []).slice(0, 3)" :key="it.id + it.occurrence" class="cal-chip">
                {{ it.start_time || '·' }} {{ it.title }}
              </span>
              <span v-if="(byDay.get(c.iso) || []).length > 3" class="cal-chip more">+{{ (byDay.get(c.iso) || []).length - 3 }}</span>
            </span>
          </button>
        </div>

        <aside class="cal-panel">
          <h2>{{ selected }} <small>{{ dayItems.length }} 项</small></h2>
          <p v-if="!dayItems.length" class="cal-hint">这一天还没有日程，用下面表单添加。</p>
          <ul class="cal-list">
            <li v-for="it in dayItems" :key="it.id + it.occurrence" class="cal-item" :class="{ editing: editingId === it.id }">
              <div class="cal-item-main">
                <span class="cal-time">{{ it.start_time || '全天' }}{{ it.end_time ? '–' + it.end_time : '' }}</span>
                <span class="cal-title">{{ it.title }}</span>
                <span v-if="it.place" class="cal-place">{{ it.place }}</span>
                <span v-if="it.repeat_rule !== 'none'" class="cal-rule">{{ RULES.find(r => r[0] === it.repeat_rule)?.[1] }}</span>
              </div>
              <div class="cal-item-ops">
                <GlassButton width="30" height="24" :radius="8" plain @click="edit(it)">编辑</GlassButton>
                <GlassButton width="30" height="24" :radius="8" plain @click="remove(it)">删</GlassButton>
              </div>
            </li>
          </ul>

          <form class="cal-form" @submit.prevent="save">
            <h3>{{ editingId ? '编辑事件' : '新增事件' }}</h3>
            <input v-model="form.title" class="cal-input" placeholder="标题（必填）" maxlength="60">
            <div class="cal-row">
              <input v-model="form.start_time" class="cal-input" placeholder="开始 HH:MM" pattern="\d{2}:\d{2}">
              <input v-model="form.end_time" class="cal-input" placeholder="结束 HH:MM" pattern="\d{2}:\d{2}">
            </div>
            <input v-model="form.place" class="cal-input" placeholder="地点（选填）" maxlength="60">
            <div class="cal-row">
              <select v-model="form.repeat_rule" class="cal-input">
                <option v-for="[v, label] in RULES" :key="v" :value="v">{{ label }}</option>
              </select>
              <input v-if="form.repeat_rule !== 'none'" v-model="form.repeat_until" class="cal-input" type="date" title="重复截止（选填）">
            </div>
            <GlassButton width="100%" height="34" :radius="10" :disabled="saving">
              {{ editingId ? '保存修改' : '添加到日程' }}
            </GlassButton>
          </form>
        </aside>
      </div>
    </DataState>
  </section>
</template>

<style scoped>
/* 深色液态玻璃配方同第 18 节裁决；月格/面板不再引 GlassSurface（小宿主暗斑教训）。 */
.cal-page { display: flex; flex-direction: column; gap: 14px; padding: 4px 2px 24px; }
.cal-head { display: flex; align-items: flex-end; justify-content: space-between; gap: 12px; flex-wrap: wrap; }
.cal-head h1 { margin: 0; font-size: 22px; color: var(--ink, #e8eefc); }
.cal-sub { margin: 4px 0 0; font-size: 12px; color: rgba(232, 238, 252, 0.55); }
.cal-nav { display: flex; align-items: center; gap: 8px; }
.cal-month { font-variant-numeric: tabular-nums; font-size: 15px; color: var(--ink, #e8eefc); min-width: 64px; text-align: center; }
.cal-body { display: grid; grid-template-columns: minmax(0, 1fr) 340px; gap: 14px; align-items: start; }
@media (max-width: 1080px) { .cal-body { grid-template-columns: 1fr; } }
.cal-grid { display: grid; grid-template-columns: repeat(7, minmax(0, 1fr)); gap: 6px; }
.cal-hint {
  margin: 4px 0 10px;
  font-size: 12.5px;
  color: var(--ink-3);
}
/* 窄屏月格：86px  min-height 在 46px 宽格子上是竖长方形；压矮并隐藏 chips（日面板看明细） */
@media (max-width: 720px) {
  .cal-cell { min-height: 44px; padding: 4px 6px; overflow: hidden; }
  .cal-chips { display: none; }
  .cal-daynum { font-size: 12px; }
}
.cal-week { text-align: center; font-size: 12px; color: rgba(232, 238, 252, 0.5); padding: 4px 0; }
.cal-cell {
  display: flex; flex-direction: column; gap: 4px; align-items: flex-start;
  min-height: 86px; padding: 6px 8px; text-align: left; cursor: pointer;
  border: 1px solid rgba(255, 255, 255, 0.08); border-radius: 10px;
  background: linear-gradient(180deg, rgba(255, 255, 255, 0.06), rgba(255, 255, 255, 0.02));
  -webkit-backdrop-filter: blur(6px) saturate(1.4); backdrop-filter: blur(6px) saturate(1.4);
  color: var(--ink, #e8eefc); transition: border-color 0.15s, background 0.15s;
}
.cal-cell:hover { border-color: rgba(255, 255, 255, 0.22); }
.cal-cell.out { opacity: 0.35; }
.cal-cell.today { border-color: rgba(125, 170, 255, 0.65); }
.cal-cell.on { border-color: rgba(255, 255, 255, 0.75); background: linear-gradient(180deg, rgba(255, 255, 255, 0.12), rgba(255, 255, 255, 0.05)); }
.cal-daynum { font-size: 12px; font-variant-numeric: tabular-nums; opacity: 0.8; }
.cal-chips { display: flex; flex-direction: column; gap: 3px; width: 100%; }
.cal-chip {
  font-size: 11px; line-height: 1.5; white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
  padding: 1px 6px; border-radius: 6px; background: rgba(125, 170, 255, 0.16); color: #cfe0ff;
}
.cal-chip.more { background: rgba(255, 255, 255, 0.1); color: rgba(232, 238, 252, 0.7); }
.cal-panel {
  display: flex; flex-direction: column; gap: 10px; padding: 12px;
  border: 1px solid rgba(255, 255, 255, 0.12); border-radius: 14px;
  background: linear-gradient(180deg, rgba(20, 26, 40, 0.6), rgba(13, 18, 30, 0.55));
  -webkit-backdrop-filter: blur(10px) saturate(1.4); backdrop-filter: blur(10px) saturate(1.4);
}
.cal-panel h2 { margin: 0; font-size: 15px; color: var(--ink, #e8eefc); }
.cal-panel h2 small { font-weight: 400; color: rgba(232, 238, 252, 0.5); margin-left: 6px; }
.cal-list { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: 6px; }
.cal-item {
  display: flex; justify-content: space-between; gap: 8px; align-items: center;
  padding: 6px 8px; border-radius: 10px; border: 1px solid rgba(255, 255, 255, 0.08);
  background: rgba(255, 255, 255, 0.04);
}
.cal-item.editing { border-color: rgba(125, 170, 255, 0.6); }
.cal-item-main { display: flex; flex-direction: column; gap: 2px; min-width: 0; }
.cal-time { font-size: 11px; color: rgba(232, 238, 252, 0.55); font-variant-numeric: tabular-nums; }
.cal-title { font-size: 13px; color: var(--ink, #e8eefc); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.cal-place, .cal-rule { font-size: 11px; color: rgba(232, 238, 252, 0.6); }
.cal-item-ops { display: flex; gap: 6px; flex: none; }
.cal-form { display: flex; flex-direction: column; gap: 8px; border-top: 1px solid rgba(255, 255, 255, 0.1); padding-top: 10px; }
.cal-form h3 { margin: 0; font-size: 13px; color: var(--ink, #e8eefc); }
.cal-row { display: flex; gap: 8px; }
.cal-row .cal-input { flex: 1; min-width: 0; }
.cal-input {
  width: 100%; padding: 7px 10px; border-radius: 9px; font-size: 13px;
  border: 1px solid rgba(255, 255, 255, 0.14); background: rgba(10, 14, 24, 0.5);
  color: var(--ink, #e8eefc); color-scheme: dark;
}
.cal-input::placeholder { color: rgba(232, 238, 252, 0.4); }
</style>
