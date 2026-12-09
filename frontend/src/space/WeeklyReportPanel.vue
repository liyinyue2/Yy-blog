<script setup>
/**
 * 周报复盘面板（P2.5 + P2.6 AI 分析）：数字全部来自后端现算/快照，前端只做展示。
 * - 周切换：上一周 / 下一周（不晚于本周）/ 回到本周
 * - 生成/重算：POST /weekly/generate（同周 UPSERT，不堆积多份；这也是唯一触发模型分析的入口）
 * - 历史快照：点击载入已生成的周
 *
 * 数字与解读严格分离：统计卡片只读 `payload`，AI 分析只读 `payload.analysis.text`。
 * 模型不可用时 `analysis_source = "rule"`，标签显示「规则建议（模型不可用）」，
 * 正文是规则摘要，界面功能不降级。
 */
import { computed, onMounted, ref } from 'vue'
import { api, errOf } from '../api/client'
import GlassButton from '../components/vue-bits/GlassButton.vue'

const emit = defineEmits(['close'])

const loading = ref(false)
const generating = ref(false)
const note = ref('')
const report = ref(null)
const history = ref([])
const showCaveats = ref(false)
const anchor = ref('')           // 当前查看周的锚点日期（YYYY-MM-DD）

const dayKey = d => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`
const todayKey = dayKey(new Date())

const weekMonday = key => {
  const d = new Date(key + 'T12:00:00')
  d.setDate(d.getDate() - ((d.getDay() + 6) % 7))
  return dayKey(d)
}
const thisMonday = weekMonday(todayKey)
const isThisWeek = computed(() => !!anchor.value && weekMonday(anchor.value) === thisMonday)

const payload = computed(() => report.value?.payload || null)
const tasks = computed(() => payload.value?.tasks || null)
const focus = computed(() => payload.value?.focus || null)
const plans = computed(() => payload.value?.plans || [])
const advice = computed(() => payload.value?.advice || [])
const maxDayMinutes = computed(() =>
  Math.max(1, ...(focus.value?.by_day || []).map(d => d.minutes || 0)))

// AI 分析：文本只来自 payload.analysis，来源标签只认 analysis_source
const analysis = computed(() => report.value?.analysis || null)
const analysisText = computed(() => (analysis.value?.text || '').trim())
const analysisSource = computed(() =>
  report.value?.analysis_source || analysis.value?.source || 'rule')
const sourceLabel = computed(() => {
  if (analysisSource.value === 'model') return 'AI 分析'
  // 未生成快照的周从未调用过模型，不能笼统标成"模型不可用"（模型可能是好的）
  if (report.value && report.value.generated === false) return '规则建议（未生成）'
  return '规则建议（模型不可用）'
})
const analysisChars = computed(() => analysisText.value.length)

const stats = computed(() => {
  const t = tasks.value, f = focus.value
  if (!t || !f) return []
  return [
    { label: '到期任务', value: t.due, sub: `完成 ${t.due_done} · 完成率 ${t.completion_rate}%` },
    { label: '本周逾期', value: t.due_overdue, sub: `累计逾期 ${t.overdue_open}`, warn: t.due_overdue > 0 },
    { label: '新增任务', value: t.created, sub: `其中已完成 ${t.created_done}` },
    { label: '专注时长', value: `${f.minutes} 分`, sub: `${f.sessions} 次 · 活跃 ${f.active_days} 天` },
  ]
})

const load = async (week = '') => {
  loading.value = true
  note.value = ''
  const r = await api('/api/space/reports/weekly' + (week ? `?week=${encodeURIComponent(week)}` : ''))
  loading.value = false
  if (!r.ok) { note.value = errOf(r.data, '读取周报失败'); return }
  report.value = r.data
  anchor.value = r.data.week_start || week || todayKey
}
const loadHistory = async () => {
  const r = await api('/api/space/reports/weekly/history?limit=8')
  if (r.ok) history.value = r.data.items || []
}
const generate = async () => {
  if (generating.value) return
  generating.value = true
  note.value = ''
  const r = await api('/api/space/reports/weekly/generate', {
    method: 'POST', body: JSON.stringify({ week: anchor.value || '' }),
  })
  generating.value = false
  if (!r.ok) { note.value = errOf(r.data, '生成失败'); return }
  report.value = r.data
  anchor.value = r.data.week_start
  await loadHistory()
}
const shiftWeek = async delta => {
  const base = new Date((anchor.value || todayKey) + 'T12:00:00')
  base.setDate(base.getDate() + delta * 7)
  const key = dayKey(base)
  if (weekMonday(key) > thisMonday) return
  await load(key)
}
const openHistory = async h => { await load(h.week_start) }

const levelText = l => (l === 'high' ? '重要' : l === 'warn' ? '提醒' : '提示')
const fmtDay = d => (d || '').slice(5)

onMounted(async () => {
  await load()
  await loadHistory()
})
</script>

<template>
  <div class="wr-panel">
    <div class="wr-head">
      <div class="wr-head-text">
        <h3>周报复盘</h3>
        <p class="wr-sub">数字由数据库现算，模型只做解读；快照按周幂等保存</p>
      </div>
      <button type="button" class="wr-close" title="关闭" @click="emit('close')">×</button>
    </div>
    <div class="wr-bar">
      <div class="wr-week-nav">
        <button type="button" class="wr-nav-btn" title="上一周" @click="shiftWeek(-1)">‹</button>
        <span class="wr-range">{{ report ? `${report.week_start} ~ ${report.week_end}` : '加载中…' }}</span>
        <button type="button" class="wr-nav-btn" title="下一周"
                :disabled="isThisWeek" @click="shiftWeek(1)">›</button>
        <button v-if="!isThisWeek" type="button" class="wr-today" @click="load()">回到本周</button>
      </div>
      <div class="wr-bar-right">
        <span v-if="report" class="wr-state" :class="{ live: !report.generated }">
          {{ report.generated ? `快照 · ${(report.generated_at || '').slice(0, 16).replace('T', ' ')}` : '现算 · 未生成快照' }}
        </span>
        <GlassButton class="wr-gen" :width="88" :height="30" :radius="10"
                     :disabled="generating || loading"
                     @click="generate">{{ generating ? '生成中…' : (report && report.generated ? '重算本周' : '生成周报') }}</GlassButton>
      </div>
    </div>

    <p v-if="note" class="wr-note">{{ note }}</p>
    <p v-if="loading && !report" class="wr-empty">正在读取周报数据…</p>

    <template v-if="payload">
      <p class="wr-summary">{{ report.summary }}</p>

      <div class="wr-stats">
        <div v-for="s in stats" :key="s.label" class="wr-stat" :class="{ warn: s.warn }">
          <span class="wr-stat-value">{{ s.value }}</span>
          <span class="wr-stat-label">{{ s.label }}</span>
          <span class="wr-stat-sub">{{ s.sub }}</span>
        </div>
      </div>

      <section class="wr-block wr-ai">
        <div class="wr-ai-head">
          <h4>AI 分析</h4>
          <span class="wr-ai-badge" :class="{ rule: analysisSource !== 'model' }">{{ sourceLabel }}</span>
          <span v-if="analysis && analysis.model" class="wr-ai-meta">{{ analysis.model }}</span>
          <span v-if="analysis && analysis.duration_ms" class="wr-ai-meta">{{ analysis.duration_ms }} ms</span>
        </div>
        <p v-if="analysisText" class="wr-ai-text">{{ analysisText }}</p>
        <p v-else class="wr-empty">暂无分析文本</p>
        <p v-if="analysis && analysis.error" class="wr-ai-err">{{ analysis.error }}</p>
        <p v-else class="wr-ai-tip">
          以上为对数字的定性解读（{{ analysisChars }} 字）；统计口径仍以上方摘要与统计卡片为准。
        </p>
      </section>

      <div class="wr-cols">
        <section class="wr-block">
          <h4>专注分布（按天）</h4>
          <template v-if="focus && focus.by_day.length">
            <div class="wr-days">
              <div v-for="d in focus.by_day" :key="d.day" class="wr-day" :title="`${d.day} · ${d.sessions} 次 · ${d.minutes} 分钟`">
                <div class="wr-day-bar" :style="{ height: Math.max(4, Math.round(d.minutes / maxDayMinutes * 56)) + 'px' }"></div>
                <span class="wr-day-label">{{ fmtDay(d.day) }}</span>
              </div>
            </div>
            <ul v-if="focus.by_project.length" class="wr-proj">
              <li v-for="p in focus.by_project" :key="p.project_id ?? p.project">
                <span class="wr-proj-name">{{ p.project }}</span>
                <span class="wr-proj-min">{{ p.minutes }} 分 · {{ p.sessions }} 次</span>
              </li>
            </ul>
          </template>
          <p v-else class="wr-empty">本周没有已完成的专注记录</p>
        </section>

        <section class="wr-block">
          <h4>计划表现</h4>
          <ul v-if="plans.length" class="wr-plans">
            <li v-for="p in plans" :key="p.project_id">
              <div class="wr-plan-head">
                <span class="wr-plan-name">{{ p.name }}</span>
                <span class="wr-plan-rate">{{ p.done }}/{{ p.total }} · {{ p.rate }}%</span>
              </div>
              <div class="wr-plan-bar"><i :style="{ width: Math.min(100, p.rate) + '%' }"></i></div>
              <p class="wr-plan-sub">
                当前阶段：{{ p.current_phase || '—' }}
                <span v-if="p.overdue" class="wr-overdue">逾期 {{ p.overdue }}</span>
              </p>
            </li>
          </ul>
          <p v-else class="wr-empty">暂无带阶段的计划项目</p>
        </section>
      </div>

      <section class="wr-block">
        <h4>改进建议（规则驱动，数字均来自上方统计）</h4>
        <ul class="wr-advice">
          <li v-for="(a, i) in advice" :key="i" :class="'lv-' + a.level">
            <span class="wr-advice-tag">{{ levelText(a.level) }}</span>
            <span>{{ a.text }}</span>
          </li>
        </ul>
      </section>

      <div class="wr-foot">
        <button type="button" class="wr-caveats-btn" @click="showCaveats = !showCaveats">
          统计口径说明 {{ showCaveats ? '▴' : '▾' }}
        </button>
        <ul v-if="showCaveats" class="wr-caveats">
          <li v-for="(c, i) in payload.caveats" :key="i">{{ c }}</li>
        </ul>
      </div>

      <section v-if="history.length" class="wr-block">
        <h4>历史周报</h4>
        <div class="wr-history">
          <button v-for="h in history" :key="h.id" type="button" class="wr-history-item"
                  :class="{ on: report && report.week_start === h.week_start }"
                  :title="h.summary" @click="openHistory(h)">
            {{ h.week_start }} ~ {{ h.week_end }}
          </button>
        </div>
      </section>
    </template>
  </div>
</template>

<style scoped>
/* 抽屉盖在对话之上：用更实一档的玻璃，保证文字不被下层对话干扰 */
.wr-panel {
  position: absolute; inset: 0; z-index: 25;
  display: flex; flex-direction: column; gap: 12px;
  padding: 14px 20px 20px; overflow-y: auto;
  background: var(--glass-bg-strong);
  -webkit-backdrop-filter: var(--glass-blur-thin); backdrop-filter: var(--glass-blur-thin);
}
.wr-head {
  display: flex; align-items: flex-start; justify-content: space-between;
  padding-bottom: 10px; border-bottom: 1px solid var(--ai-border);
}
.wr-head h3 { margin: 0; font-size: 13.5px; font-weight: 600; color: var(--ai-text); }
.wr-sub { margin: 4px 0 0; font-size: 10.5px; color: var(--ai-muted); }
.wr-close {
  width: 24px; height: 24px; flex: none; border: 1px solid transparent; border-radius: var(--ai-r-sm);
  background: none; color: var(--ai-muted); font-size: 16px; line-height: 1; cursor: pointer;
}
.wr-close:hover { background: var(--gbtn-bg-soft); border-color: var(--hairline); }
.wr-bar { display: flex; align-items: center; justify-content: space-between; gap: 10px; flex-wrap: wrap; }
.wr-week-nav { display: inline-flex; align-items: center; gap: 6px; }
.wr-nav-btn {
  width: 26px; height: 26px; border: 1px solid var(--hairline); border-radius: var(--ai-r-sm);
  background: var(--gbtn-bg); color: var(--ai-text); font-size: 15px; line-height: 1; cursor: pointer;
  box-shadow: var(--gbtn-rim);
}
.wr-nav-btn:hover:not(:disabled) { background: var(--gbtn-bg-hover); color: var(--ai-accent); }
.wr-nav-btn:disabled { opacity: .4; cursor: not-allowed; }
.wr-range { font-size: 13px; font-weight: 600; color: var(--ai-text); font-variant-numeric: tabular-nums; }
/* vue-bits GlassSurface 迁移（2026-12-08）：生成按钮改 GlassButton，scoped 补墨色 */
.wr-gen :deep(.gs-btn) { color: #dbe7ff; font-weight: 500; }
.wr-today { border: 0; background: none; color: var(--ai-accent); font-size: 12px; cursor: pointer; padding: 4px 6px; }
.wr-bar-right { display: inline-flex; align-items: center; gap: 10px; }
.wr-state { font-size: 11px; color: var(--ai-muted); }
.wr-state.live { color: var(--ai-warn); }
.wr-note { margin: 0; font-size: 12px; color: var(--ai-danger); }
.wr-empty { margin: 4px 0; font-size: 12px; color: var(--ai-muted); }
.wr-summary {
  margin: 0; padding: 10px 12px; font-size: 12.5px; line-height: 1.7; color: var(--ai-text);
  background: var(--ai-accent-soft); border-radius: var(--ai-r-sm);
}
.wr-stats { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 8px; }
.wr-stat {
  display: flex; flex-direction: column; gap: 2px; padding: 10px 12px;
  border: 1px solid var(--hairline); border-radius: var(--ai-r-md); background: var(--gbtn-bg);
  -webkit-backdrop-filter: var(--gbtn-blur); backdrop-filter: var(--gbtn-blur);
}
.wr-stat.warn { border-color: color-mix(in srgb, var(--ai-danger) 40%, var(--hairline)); }
.wr-stat-value { font-size: 18px; font-weight: 650; color: var(--ai-text); font-variant-numeric: tabular-nums; }
.wr-stat.warn .wr-stat-value { color: var(--ai-danger); }
.wr-stat-label { font-size: 11.5px; color: var(--ai-muted); }
.wr-stat-sub { font-size: 10.5px; color: var(--ai-muted); }
.wr-ai-head { display: flex; align-items: center; gap: 8px; margin-bottom: 8px; flex-wrap: wrap; }
.wr-ai-head h4 { margin: 0; }
.wr-ai-badge {
  padding: 1px 8px; border-radius: 999px; font-size: 10.5px;
  color: var(--ai-accent); border: 1px solid color-mix(in srgb, var(--ai-accent) 45%, var(--ai-border));
  background: var(--ai-accent-soft);
}
.wr-ai-badge.rule {
  color: var(--ai-warn); border-color: color-mix(in srgb, var(--ai-warn) 45%, var(--hairline));
  background: color-mix(in srgb, var(--ai-warn) 10%, transparent);
}
.wr-ai-meta { font-size: 10.5px; color: var(--ai-muted); font-variant-numeric: tabular-nums; }
.wr-ai-text {
  margin: 0; font-size: 12.5px; line-height: 1.75; color: var(--ai-text);
  white-space: pre-line; word-break: break-word;
}
.wr-ai-err { margin: 8px 0 0; font-size: 11px; color: var(--ai-warn); }
.wr-ai-tip { margin: 8px 0 0; font-size: 11px; color: var(--ai-muted); }
.wr-cols { display: grid; grid-template-columns: 1fr 1fr; gap: 8px; }
.wr-block {
  padding: 12px 14px; border: 1px solid var(--hairline); border-radius: var(--ai-r-md);
  background: var(--gbtn-bg);
}
.wr-block h4 { margin: 0 0 10px; font-size: 12px; font-weight: 600; color: var(--ai-muted); }
.wr-days { display: flex; align-items: flex-end; gap: 8px; height: 78px; padding: 0 2px; }
.wr-day { display: flex; flex-direction: column; align-items: center; justify-content: flex-end; gap: 4px; flex: 1; }
.wr-day-bar { width: 100%; max-width: 26px; border-radius: 4px 4px 2px 2px; background: var(--ai-accent); opacity: .8; }
.wr-day-label { font-size: 10px; color: var(--ai-muted); font-variant-numeric: tabular-nums; }
.wr-proj { list-style: none; margin: 10px 0 0; padding: 8px 0 0; border-top: 1px dashed var(--ai-border); display: flex; flex-direction: column; gap: 4px; }
.wr-proj li { display: flex; justify-content: space-between; gap: 8px; font-size: 11.5px; }
.wr-proj-name { color: var(--ai-text); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.wr-proj-min { color: var(--ai-muted); flex: none; font-variant-numeric: tabular-nums; }
.wr-plans { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: 10px; }
.wr-plan-head { display: flex; justify-content: space-between; gap: 8px; font-size: 12px; }
.wr-plan-name { color: var(--ai-text); font-weight: 500; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.wr-plan-rate { color: var(--ai-muted); flex: none; font-variant-numeric: tabular-nums; }
.wr-plan-bar { height: 5px; margin: 5px 0 4px; border-radius: 3px; background: color-mix(in srgb, var(--ink) 8%, transparent); overflow: hidden; }
.wr-plan-bar i { display: block; height: 100%; border-radius: 3px; background: var(--ai-ok); }
.wr-plan-sub { margin: 0; font-size: 11px; color: var(--ai-muted); }
.wr-overdue { margin-left: 8px; color: var(--ai-danger); }
.wr-advice { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: 8px; }
.wr-advice li { display: flex; gap: 8px; font-size: 12.5px; line-height: 1.65; color: var(--ai-text); }
.wr-advice-tag {
  flex: none; height: fit-content; margin-top: 2px; padding: 1px 7px; border-radius: 999px;
  font-size: 10.5px; border: 1px solid var(--hairline); color: var(--ai-muted);
  background: color-mix(in srgb, var(--ink) 5%, transparent);
}
.wr-advice li.lv-high .wr-advice-tag {
  color: var(--ai-danger);
  border-color: color-mix(in srgb, var(--ai-danger) 40%, var(--hairline));
  background: color-mix(in srgb, var(--ai-danger) 10%, transparent);
}
.wr-advice li.lv-warn .wr-advice-tag {
  color: var(--ai-warn);
  border-color: color-mix(in srgb, var(--ai-warn) 45%, var(--hairline));
  background: color-mix(in srgb, var(--ai-warn) 10%, transparent);
}
.wr-foot { display: flex; flex-direction: column; gap: 6px; }
.wr-caveats-btn { border: 0; background: none; padding: 0; text-align: left; font-size: 11.5px; color: var(--ai-muted); cursor: pointer; }
.wr-caveats-btn:hover { color: var(--ai-text); }
.wr-caveats { margin: 0; padding-left: 18px; font-size: 11px; line-height: 1.7; color: var(--ai-muted); }
.wr-history { display: flex; flex-wrap: wrap; gap: 6px; }
.wr-history-item {
  padding: 5px 10px; border: 1px solid var(--hairline); border-radius: 999px; background: var(--gbtn-bg);
  font-size: 11px; color: var(--ai-muted); cursor: pointer; font-variant-numeric: tabular-nums;
}
.wr-history-item:hover { background: var(--gbtn-bg-hover); color: var(--ai-accent); }
.wr-history-item.on { border-color: var(--ai-accent); color: var(--ai-accent); background: var(--ai-accent-soft); }
@media (max-width: 768px) {
  .wr-panel { padding: 12px 14px 16px; }
  .wr-stats { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .wr-cols { grid-template-columns: 1fr; }
}
</style>
