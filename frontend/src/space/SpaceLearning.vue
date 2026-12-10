<script setup>
/**
 * SpaceLearning —— 学习记录（S3 增量 4）：记录 CRUD + 统计视图。
 * 统计口径由服务端给出（周一起算的自然周、近 14 天 series、top topics），
 * 前端只画不计算，避免前后端口径漂移。
 */
import { ref, computed, onMounted } from 'vue'
import { api, asList, errOf } from '../api/client'
import DataState from '../components/ui/DataState.vue'
import GlassButton from '../components/vue-bits/GlassButton.vue'
import { confirmAsk } from '../composables/useConfirm'

const records = ref([])
const stats = ref(null)
const state = ref('loading')
const note = ref('')
const showForm = ref(false)
const editingId = ref(0)
const form = ref({ title: '', topic: '', minutes: 30, record_date: '', note: '' })

const fmtMin = m => (m >= 60 ? Math.floor(m / 60) + ' 小时 ' + (m % 60 ? (m % 60) + ' 分' : '') : m + ' 分钟')
const fmtDay = d => (d || '').slice(5).replace('-', '/')

const load = async () => {
  state.value = 'loading'
  const [r1, r2] = await Promise.all([api('/api/learning/records'), api('/api/learning/stats?days=14')])
  if (!r1.ok || !r2.ok) { state.value = 'error'; note.value = errOf(r1.data, '加载失败'); return }
  records.value = asList(r1.data)
  stats.value = r2.data
  state.value = records.value.length ? 'ok' : 'empty'
}

const peak = computed(() => Math.max(30, ...(stats.value?.series || []).map(s => s.minutes)))

const openCreate = () => {
  editingId.value = 0
  form.value = { title: '', topic: '', minutes: 30, record_date: new Date().toISOString().slice(0, 10), note: '' }
  showForm.value = true
}
const openEdit = r => {
  editingId.value = r.id
  form.value = { title: r.title, topic: r.topic, minutes: r.minutes, record_date: r.record_date, note: r.note }
  showForm.value = true
}
const save = async () => {
  if (!form.value.title.trim()) { note.value = '标题必填'; return }
  const body = JSON.stringify({ ...form.value, title: form.value.title.trim(), minutes: Number(form.value.minutes) || 0 })
  const r = editingId.value
    ? await api('/api/learning/records/' + editingId.value, { method: 'PUT', body })
    : await api('/api/learning/records', { method: 'POST', body })
  if (!r.ok) { note.value = errOf(r.data, '保存失败'); return }
  showForm.value = false
  note.value = '已保存：' + form.value.title
  load()
}
const remove = async r => {
  const okc = await confirmAsk('删除记录「' + r.title + '」？不可恢复。')
  if (!okc) return
  const res = await api('/api/learning/records/' + r.id, { method: 'DELETE' })
  note.value = res.ok ? '已删除：' + r.title : errOf(res.data, '删除失败')
  load()
}

onMounted(load)
</script>

<template>
  <section class="space-page learn-page">
    <header class="ln-head">
      <div>
        <h2>学习记录</h2>
        <p class="ln-sub">按天记投入（分钟）与主题；统计视图由服务端给出，周一起算自然周。</p>
      </div>
      <GlassButton :width="108" :height="34" :radius="10" @click="openCreate">新建记录</GlassButton>
    </header>

    <DataState :state="state" empty-text="还没有学习记录，点「新建记录」开始积累。">
      <div v-if="stats" class="ln-stats">
        <div class="ln-stat"><strong>{{ stats.count }}</strong><span>记录数</span></div>
        <div class="ln-stat"><strong>{{ fmtMin(stats.total_minutes) }}</strong><span>累计投入</span></div>
        <div class="ln-stat"><strong>{{ fmtMin(stats.week_minutes) }}</strong><span>本周投入</span></div>
        <div class="ln-stat"><strong>{{ stats.active_days }}</strong><span>活跃天数</span></div>
      </div>
      <div v-if="stats && stats.series.length" class="ln-chart" :aria-label="'近14天投入柱状图'">
        <div v-for="s in stats.series" :key="s.day" class="ln-bar-col" :title="s.day + ' · ' + s.minutes + ' 分钟'">
          <div class="ln-bar" :style="{ height: Math.round((s.minutes / peak) * 100) + '%' }"></div>
          <span class="ln-bar-lb">{{ fmtDay(s.day) }}</span>
        </div>
      </div>
      <div v-if="stats && stats.top_topics.length" class="ln-topics">
        <span v-for="t in stats.top_topics" :key="t.topic" class="ln-topic">{{ t.topic }} · {{ fmtMin(t.minutes) }}</span>
      </div>

      <div v-if="showForm" class="ln-form">
        <input v-model="form.title" placeholder="标题（必填）" class="ln-in" />
        <input v-model="form.topic" placeholder="主题（选填，如 数学/语言）" class="ln-in" />
        <input v-model.number="form.minutes" type="number" min="0" max="1440" class="ln-in ln-w" placeholder="分钟" />
        <input v-model="form.record_date" type="date" class="ln-in ln-w" />
        <input v-model="form.note" placeholder="笔记（选填）" class="ln-in" />
        <div class="ln-form-acts">
          <GlassButton :width="88" :height="32" :radius="9" @click="save">保存</GlassButton>
          <GlassButton :width="88" :height="32" :radius="9" plain @click="showForm = false">取消</GlassButton>
        </div>
      </div>

      <ul class="ln-list">
        <li v-for="r in records" :key="r.id" class="ln-row">
          <span class="ln-date">{{ r.record_date }}</span>
          <span class="ln-title">{{ r.title }}</span>
          <span v-if="r.topic" class="ln-chip">{{ r.topic }}</span>
          <span class="ln-min">{{ fmtMin(r.minutes) }}</span>
          <span v-if="r.note" class="ln-note" :title="r.note">{{ r.note }}</span>
          <span class="ln-acts">
            <button type="button" class="ln-act" @click="openEdit(r)">编辑</button>
            <button type="button" class="ln-act del" @click="remove(r)">删</button>
          </span>
        </li>
      </ul>
    </DataState>
    <p v-if="note" class="ln-note-line">{{ note }}</p>
  </section>
</template>

<style scoped>
.learn-page { padding: 18px 20px; }
.ln-head { display: flex; align-items: center; justify-content: space-between; gap: 14px; margin-bottom: 14px; }
.ln-head h2 { margin: 0; font-size: 20px; }
.ln-sub { margin: 4px 0 0; font-size: 12.5px; color: rgba(226, 236, 250, 0.62); }
.ln-stats { display: grid; grid-template-columns: repeat(auto-fit, minmax(140px, 1fr)); gap: 10px; margin-bottom: 14px; }
.ln-stat { display: flex; flex-direction: column; gap: 2px; padding: 10px 14px; border-radius: 12px;
  background: linear-gradient(180deg, rgba(255, 255, 255, 0.07), rgba(255, 255, 255, 0.03));
  border: 1px solid rgba(255, 255, 255, 0.10); }
.ln-stat strong { font-size: 17px; }
.ln-stat span { font-size: 11.5px; color: rgba(226, 236, 250, 0.55); }
.ln-chart { display: flex; align-items: flex-end; gap: 6px; height: 96px; padding: 10px 12px 4px; margin-bottom: 10px;
  border-radius: 12px; background: rgba(10, 14, 24, 0.35); border: 1px solid rgba(255, 255, 255, 0.08); }
.ln-bar-col { flex: 1; display: flex; flex-direction: column; align-items: center; justify-content: flex-end; height: 100%; gap: 4px; }
.ln-bar { width: 100%; max-width: 26px; min-height: 2px; border-radius: 4px 4px 2px 2px;
  background: linear-gradient(180deg, rgba(125, 170, 255, 0.85), rgba(125, 170, 255, 0.35)); }
.ln-bar-lb { font-size: 9.5px; color: rgba(226, 236, 250, 0.45); white-space: nowrap; }
.ln-topics { display: flex; flex-wrap: wrap; gap: 6px; margin-bottom: 12px; }
.ln-topic { padding: 3px 10px; border-radius: 999px; font-size: 11.5px; color: #cfe0ff;
  background: rgba(125, 170, 255, 0.14); border: 1px solid rgba(125, 170, 255, 0.24); }
.ln-form { display: grid; grid-template-columns: 2fr 1.4fr 1fr 1fr; gap: 8px; padding: 12px; margin-bottom: 12px;
  border-radius: 12px; background: rgba(255, 255, 255, 0.05); border: 1px solid rgba(255, 255, 255, 0.10); }
.ln-in { padding: 7px 10px; font-size: 13px; border-radius: 9px; color: inherit;
  background: rgba(10, 14, 24, 0.45); border: 1px solid rgba(255, 255, 255, 0.12); }
.ln-form-acts { grid-column: 1 / -1; display: flex; gap: 8px; }
.ln-list { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: 6px; }
.ln-row { display: flex; align-items: center; gap: 10px; padding: 9px 12px; border-radius: 10px;
  background: rgba(255, 255, 255, 0.04); border: 1px solid rgba(255, 255, 255, 0.08); font-size: 13px; }
.ln-date { font-variant-numeric: tabular-nums; color: rgba(226, 236, 250, 0.6); font-size: 12px; }
.ln-title { font-weight: 600; }
.ln-chip { padding: 1px 8px; border-radius: 999px; font-size: 11px; color: #cfe0ff; background: rgba(125, 170, 255, 0.14); }
.ln-min { margin-left: auto; color: rgba(226, 236, 250, 0.75); font-size: 12px; white-space: nowrap; }
.ln-note { max-width: 260px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
  color: rgba(226, 236, 250, 0.45); font-size: 12px; }
.ln-acts { display: flex; gap: 6px; }
.ln-act { padding: 4px 10px; font-size: 12px; border-radius: 8px; cursor: pointer; color: rgba(226, 236, 250, 0.82);
  background: rgba(255, 255, 255, 0.08); border: 1px solid rgba(255, 255, 255, 0.12); }
.ln-act:hover { background: rgba(255, 255, 255, 0.14); }
.ln-act.del { color: #fca5a5; background: rgba(255, 92, 92, 0.08); }
.ln-act.del:hover { background: rgba(255, 92, 92, 0.16); }
.ln-note-line { margin: 12px 0 0; font-size: 12.5px; color: rgba(226, 236, 250, 0.7); }
</style>
