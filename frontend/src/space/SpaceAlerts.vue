<script setup>
/**
 * 提醒中心 —— 风险提醒列表
 * 数据全部来自既有接口；列表只做筛选、忽略与手动体检，不新增后端能力。
 * 接口限制：limit 上限 100，无 offset；因此「加载更多」在已取回的窗口内展开。
 */
import { ref, computed, onMounted, inject } from 'vue'
import { api, asList, errOf } from '../api/client'

const LEVELS = { high: '高', medium: '中', info: '提示' }
const STATUS = [
  { value: 'open', label: '待处理' },
  { value: 'read', label: '已读' },
  { value: 'dismissed', label: '已忽略' },
]
const PAGE = 20
const MAX_ITEMS = 100

const projectId = ref('')
const status = ref('open')
const projects = ref([])
const items = ref([])
const counts = ref({ high: 0, medium: 0, info: 0 })
const shown = ref(PAGE)
const loading = ref(false)
const acting = ref(false)
const error = ref('')
const notice = ref('')
const checked = ref([])
const refreshAlertBadge = inject('refreshAlertBadge', () => {})

const levelLabel = lv => LEVELS[lv] || '提示'
const statusLabel = s => STATUS.find(x => x.value === s)?.label || s || '待处理'
const fmtTime = v => String(v || '').slice(0, 16)
const projectName = id => projects.value.find(p => String(p.id) === String(id))?.name || `项目 #${id}`
const dismissable = a => a.status === 'open' || a.status === 'read'

const projectOptions = computed(() => {
  const map = new Map()
  projects.value.forEach(p => map.set(String(p.id), { value: String(p.id), label: p.name || `项目 #${p.id}` }))
  items.value.forEach(a => {
    const k = String(a.project_id)
    if (!map.has(k)) map.set(k, { value: k, label: `项目 #${k}` })
  })
  return [...map.values()].sort((a, b) => a.label.localeCompare(b.label, 'zh-CN'))
})
const total = computed(() => items.value.length)
const visible = computed(() => items.value.slice(0, shown.value))
const hasMore = computed(() => shown.value < items.value.length)
const selectable = computed(() => visible.value.filter(dismissable))
const allChecked = computed(() => selectable.value.length > 0 && selectable.value.every(a => checked.value.includes(a.id)))
const openTotal = computed(() => counts.value.high + counts.value.medium + counts.value.info)

const load = async () => {
  loading.value = true
  error.value = ''
  notice.value = ''
  const qs = new URLSearchParams()
  if (projectId.value) qs.set('project_id', projectId.value)
  qs.set('status', status.value)
  qs.set('limit', String(MAX_ITEMS))
  const r = await api('/api/space/plans/alerts?' + qs.toString())
  loading.value = false
  if (!r.ok) {
    error.value = errOf(r.data, '提醒加载失败')
    items.value = []
    counts.value = { high: 0, medium: 0, info: 0 }
    checked.value = []
    return
  }
  items.value = asList(r.data.items)
  const c = r.data.open_counts || {}
  counts.value = { high: Number(c.high) || 0, medium: Number(c.medium) || 0, info: Number(c.info) || 0 }
  shown.value = PAGE
  checked.value = []
}

const loadProjects = async () => {
  const r = await api('/api/admin/projects')
  if (r.ok) projects.value = asList(r.data)
}

const toggleAll = e => { checked.value = e.target.checked ? selectable.value.map(a => a.id) : [] }
const toggleOne = id => {
  checked.value = checked.value.includes(id) ? checked.value.filter(x => x !== id) : [...checked.value, id]
}

const doDismiss = async ids => {
  if (!ids.length || acting.value) return
  acting.value = true
  error.value = ''
  notice.value = ''
  let ok = 0
  let fail = 0
  for (const id of ids) {
    const r = await api(`/api/space/plans/alerts/${id}/dismiss`, { method: 'POST' })
    if (r.ok) ok += 1
    else fail += 1
  }
  acting.value = false
  await load()
  refreshAlertBadge()
  notice.value = `已忽略 ${ok} 条${fail ? `，${fail} 条失败` : ''}`
}

const scan = async () => {
  if (acting.value) return
  acting.value = true
  error.value = ''
  notice.value = ''
  const qs = projectId.value ? `?project_id=${encodeURIComponent(projectId.value)}` : ''
  const r = await api('/api/space/plans/alerts/scan' + qs, { method: 'POST' })
  acting.value = false
  if (!r.ok) { error.value = errOf(r.data, '体检失败'); return }
  const d = r.data || {}
  notice.value = `体检完成：扫描 ${d.scanned || 0} 个项目，新增 ${d.created || 0} 条，跳过 ${d.skipped || 0} 条`
  await load()
  refreshAlertBadge()
}

const resetFilter = () => { projectId.value = ''; status.value = 'open'; load() }

onMounted(async () => { await loadProjects(); await load() })
</script>

<template>
  <section class="space-page alerts-page">
    <div class="sp-head">
      <div>
        <h2>提醒</h2>
        <p class="hint">计划风险体检结果；忽略后同一周期内不会重复提醒。</p>
      </div>
      <button type="button" class="g-btn--sm" :disabled="acting" @click="scan">
        {{ acting ? '处理中…' : '立即体检' }}
      </button>
    </div>

    <div class="card filter-card">
      <div class="filter-grid">
        <label>项目
          <select v-model="projectId" @change="load">
            <option value="">全部项目</option>
            <option v-for="p in projectOptions" :key="p.value" :value="p.value">{{ p.label }}</option>
          </select>
        </label>
        <label>状态
          <select v-model="status" @change="load">
            <option value="">全部状态</option>
            <option v-for="s in STATUS" :key="s.value" :value="s.value">{{ s.label }}</option>
          </select>
        </label>
        <div class="filter-summary">
          <span>筛选结果 <b>{{ total }}</b> 条</span>
          <span class="lv-high">高 {{ counts.high }}</span>
          <span class="lv-medium">中 {{ counts.medium }}</span>
          <span class="lv-info">提示 {{ counts.info }}</span>
          <span class="muted">待处理总计 {{ openTotal }}</span>
          <button type="button" class="link-btn" @click="resetFilter">重置</button>
        </div>
      </div>
    </div>

    <p v-if="error" class="notice notice-err">{{ error }}</p>
    <p v-if="notice" class="notice notice-ok">{{ notice }}</p>

    <div class="card list-card">
      <div class="list-head">
        <label class="check-all">
          <input type="checkbox" :checked="allChecked" :disabled="!selectable.length || acting" @change="toggleAll" />
          全选当前已显示
        </label>
        <button type="button" class="g-btn--sm" :disabled="!checked.length || acting" @click="doDismiss(checked)">
          批量忽略（{{ checked.length }}）
        </button>
      </div>

      <ul class="alert-list">
        <li v-for="a in visible" :key="a.id" class="alert-row" :class="{ dismissed: a.status === 'dismissed' }">
          <label v-if="dismissable(a)" class="row-check">
            <input type="checkbox" :checked="checked.includes(a.id)" @change="toggleOne(a.id)" />
            <span class="sr-only">选择 {{ a.title }}</span>
          </label>
          <span v-else class="row-check placeholder" aria-hidden="true"></span>

          <div class="row-body">
            <div class="row-top">
              <span class="al-lv" :class="'lv-' + (LEVELS[a.level] ? a.level : 'info')">{{ levelLabel(a.level) }}</span>
              <b class="row-title">{{ a.title }}</b>
              <span class="row-status">{{ statusLabel(a.status) }}</span>
            </div>
            <p v-if="a.message" class="row-msg">{{ a.message }}</p>
            <div class="row-meta">
              <span>{{ projectName(a.project_id) }}</span>
              <span>{{ fmtTime(a.created_at) }}</span>
              <span>ID {{ a.id }}</span>
            </div>
          </div>

          <button v-if="dismissable(a)" type="button" class="g-btn--sm row-dismiss" :disabled="acting" @click="doDismiss([a.id])">忽略</button>
        </li>
        <li v-if="loading" class="hint pad">正在加载…</li>
        <li v-else-if="!items.length" class="hint pad">暂无风险提醒</li>
      </ul>

      <div class="list-foot">
        <span class="hint">最多取回最近 {{ MAX_ITEMS }} 条（接口上限）</span>
        <button v-if="hasMore" type="button" class="g-btn--sm" @click="shown += PAGE">
          加载更多（{{ Math.min(PAGE, total - shown) }}）
        </button>
        <span v-else-if="total > PAGE" class="hint">已显示全部 {{ total }} 条</span>
      </div>
    </div>
  </section>
</template>

<style scoped>
/* 未处于 /space/ai/* 时 ai-scope 变量未挂载，全部用同值兜底，保持同一套视觉语言 */
.alerts-page { max-width: 1080px; margin: 0 auto; }
.alerts-page .sp-head { align-items: center; }
.alerts-page .sp-head h2 { font-size: 21px; }
.alerts-page .card {
  background: var(--ai-card, #FFFFFF);
  border: 1px solid var(--ai-border, #E8EAF0);
  border-radius: var(--ai-r-lg, 16px);
  box-shadow: var(--ai-shadow, 0 1px 2px rgba(16, 24, 40, .04));
  backdrop-filter: none; -webkit-backdrop-filter: none;
}
.alerts-page button.g-btn--sm {
  border: 1px solid var(--ai-border, #E8EAF0);
  border-radius: var(--ai-r-sm, 8px);
  background: var(--ai-card, #FFFFFF);
  color: var(--ai-text, #20242C);
  box-shadow: none; font-size: 12.5px;
}
.alerts-page button.g-btn--sm:hover:not(:disabled) { background: var(--ai-bg, #F7F8FA); transform: none; }
.alerts-page button.g-btn--sm:disabled { opacity: .5; cursor: not-allowed; }

.filter-card { margin-bottom: 14px; padding: 16px 18px; }
.filter-grid { display: grid; grid-template-columns: 180px 150px minmax(0, 1fr); gap: 16px; align-items: end; }
.filter-grid label { display: flex; flex-direction: column; gap: 6px; font-size: 11.5px; color: var(--ai-muted, #8A9099); }
.filter-grid select {
  width: 100%; padding: 8px 10px; border: 1px solid var(--ai-border, #E8EAF0);
  border-radius: var(--ai-r-sm, 8px); background: var(--ai-card, #FFFFFF);
  color: var(--ai-text, #20242C); font: inherit; font-size: 13px; outline: none;
}
.filter-grid select:focus { border-color: var(--ai-accent, #4778E8); box-shadow: 0 0 0 3px var(--ai-accent-soft, rgba(71, 120, 232, .08)); }
.filter-summary { display: flex; align-items: center; flex-wrap: wrap; gap: 12px; font-size: 12px; color: var(--ai-muted, #8A9099); }
.filter-summary b { color: var(--ai-text, #20242C); font-variant-numeric: tabular-nums; }
.filter-summary .muted { color: var(--ai-muted, #8A9099); }
.link-btn { padding: 0; background: none; box-shadow: none; color: var(--ai-accent, #4778E8); font-size: 12px; }
.link-btn:hover { background: none; color: var(--ai-accent, #4778E8); transform: none; }

.notice { margin-bottom: 14px; padding: 10px 14px; border-radius: var(--ai-r-md, 12px); font-size: 12px; }
.notice-err { color: var(--ai-danger, #D9534F); background: color-mix(in srgb, var(--ai-danger, #D9534F) 10%, transparent); }
.notice-ok { color: var(--ai-ok, #16A36A); background: color-mix(in srgb, var(--ai-ok, #16A36A) 10%, transparent); }

.list-card { padding: 16px 18px 14px; }
.list-head { display: flex; align-items: center; justify-content: space-between; gap: 12px; padding-bottom: 12px; border-bottom: 1px solid var(--ai-border, #E8EAF0); }
.check-all, .row-check { display: inline-flex; align-items: center; gap: 8px; font-size: 12px; color: var(--ai-muted, #8A9099); cursor: pointer; }
input[type="checkbox"] { width: 14px; height: 14px; accent-color: var(--ai-accent, #4778E8); }
.row-check.placeholder { width: 14px; flex: none; cursor: default; }
.sr-only { position: absolute; width: 1px; height: 1px; padding: 0; margin: -1px; overflow: hidden; clip: rect(0, 0, 0, 0); white-space: nowrap; border: 0; }

.alert-list { list-style: none; display: flex; flex-direction: column; }
.alert-row { display: flex; align-items: flex-start; gap: 12px; padding: 14px 0; border-bottom: 1px solid var(--ai-border, #E8EAF0); }
.alert-row:last-child { border-bottom: 0; }
.alert-row.dismissed { opacity: .6; }
.row-body { flex: 1; min-width: 0; }
.row-top { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.row-title { font-size: 13.5px; font-weight: 600; color: var(--ai-text, #20242C); }
.row-status { font-size: 11px; color: var(--ai-muted, #8A9099); }
.row-msg {
  margin-top: 5px; font-size: 12px; line-height: 1.5; color: var(--ai-muted, #8A9099);
  display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden;
}
.row-meta { display: flex; flex-wrap: wrap; gap: 12px; margin-top: 6px; font-size: 11px; color: var(--ai-muted, #8A9099); }
.row-dismiss { flex: none; }

.al-lv, .filter-summary span.lv-high, .filter-summary span.lv-medium, .filter-summary span.lv-info {
  display: inline-flex; align-items: center; padding: 3px 9px;
  border-radius: var(--ai-r-sm, 8px); font-size: 11px;
  background: color-mix(in srgb, currentColor 10%, transparent);
}
.lv-high { color: var(--ai-danger, #D9534F); }
.lv-medium { color: var(--ai-warn, #D99A35); }
.lv-info { color: var(--ai-muted, #8A9099); }

.list-foot { display: flex; align-items: center; justify-content: space-between; gap: 12px; padding-top: 14px; border-top: 1px solid var(--ai-border, #E8EAF0); }

@media (max-width: 760px) {
  .filter-grid { grid-template-columns: 1fr; }
  .alert-row { gap: 8px; }
  .row-dismiss { padding: 5px 10px; }
}
</style>
