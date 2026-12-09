<script setup>
/**
 * 个人知识关联面板（/space/ai/chat 内的右侧抽屉）
 *
 * 两种模式：
 *   按主题 —— 关键词检索笔记，返回 weight（关联强度）与 reason（依据）；
 *   按项目 —— 用项目目标（名称/简介/描述/技术栈/阶段目标）推荐相关笔记。
 * 点开一条笔记 → 展示已落库的关联（auto/manual），可「重新分析」= 重算并 UPSERT。
 *
 * 关联算法在 app/modules/knowledge/service.py：关键词 + 标签共现 + 同项目共现，
 * 没有向量检索；AI 配置可用时追加语义打分并标注 score_source，失败自动回退词面。
 * 每一条关联都能用一句人话解释 —— 面板把 reason 原样显示出来。
 *
 * 复用方式：PlanDetailDrawer 传 scope="todo" + scope-id 并置 embedded，
 * 本组件直接展示该维度的相关笔记，确认/忽略按钮沿用同一套展示逻辑。
 */
import { computed, onMounted, ref } from 'vue'
import { api, asList, errOf } from '../api/client'
import GlassButton from '../components/vue-bits/GlassButton.vue'
import GlassIconButton from '../components/glass/GlassIconButton.vue'

const props = defineProps({
  scope: { type: String, default: '' },        // '' | 'todo' | 'project'
  scopeId: { type: Number, default: 0 },
  embedded: { type: Boolean, default: false }, // 嵌入模式：隐藏 tabs/搜索/关系图
})
const emit = defineEmits(['close'])

const tab = ref('topic')
const q = ref('')
const projects = ref([])
const projectId = ref(0)
const items = ref([])
const total = ref(0)
const scope = ref('')
const terms = ref([])
const loading = ref(false)
const note = ref('')

const links = ref([])
const activeNote = ref(null)
const syncing = ref(false)
const deciding = ref(0)
const graph = ref(null)
const graphNote = ref('')

const hasResult = computed(() => items.value.length > 0)
const typeLabel = t => ({ project: '项目', todo: '待办', note: '笔记', article: '文章' }[t] || t)
// GET /links 返回 {note_id, items}；POST /links/sync 与 DELETE 返回 {note_id, links}
const linksOf = d => (Array.isArray(d) ? d : (d.links || d.items || []))

const TYPE_SHORT = { project: '项目', todo: '待办', note: '笔记', article: '文章' }
const clip = (s, n) => (s && s.length > n ? s.slice(0, n) + '…' : (s || ''))

const loadProjects = async () => {
  const r = await api('/api/admin/projects')
  if (!r.ok) return
  projects.value = asList(r.data).map(p => ({ id: p.id, name: p.name }))
  if (!projectId.value && projects.value.length) projectId.value = projects.value[0].id
}

const search = async () => {
  loading.value = true
  note.value = ''
  activeNote.value = null
  links.value = []
  const path = props.embedded && props.scopeId
    ? `/api/space/knowledge/related?${props.scope}_id=${props.scopeId}&limit=12`
    : tab.value === 'project'
      ? `/api/space/knowledge/related?project_id=${projectId.value}&limit=12`
      : `/api/space/knowledge/related?q=${encodeURIComponent(q.value)}&limit=12`
  const r = await api(path)
  loading.value = false
  if (!r.ok) { note.value = errOf(r.data, '查询失败'); items.value = []; return }
  items.value = asList(r.data)
  total.value = r.data.total ?? items.value.length
  const label = r.data.todo
    ? `待办「${r.data.todo.content}」`
    : r.data.project ? `项目「${r.data.project.name}」` : `关键词「${r.data.q || q.value}」`
  const via = r.data.score_source === 'model' ? 'AI 语义 + 词面' : '词面共现'
  scope.value = `${label} · ${via}`
  terms.value = (r.data.todo ? [] : (r.data.project ? r.data.project.goal_terms : r.data.terms)) || []
}

const openNote = async item => {
  activeNote.value = item
  links.value = []
  note.value = ''
  const r = await api(`/api/space/knowledge/links?note_id=${item.id}`)
  if (!r.ok) { note.value = errOf(r.data, '读取关联失败'); return }
  links.value = linksOf(r.data)
  // 未落过库时自动跑一次分析（只写 auto 关联，幂等，不清人工关联），
  // 否则用户点进来会看到一片空白，误以为"没有关联"。
  if (!links.value.length) await resync()
}

const resync = async () => {
  if (!activeNote.value || syncing.value) return
  syncing.value = true
  const r = await api('/api/space/knowledge/links/sync', {
    method: 'POST',
    body: JSON.stringify({ note_id: activeNote.value.id }),
  })
  syncing.value = false
  if (!r.ok) { note.value = errOf(r.data, '重算失败'); return }
  links.value = linksOf(r.data)
}

const unlink = async link => {
  if (!link.origin || link.origin !== 'manual') return
  const r = await api(`/api/space/knowledge/links/${link.id}`, { method: 'DELETE' })
  if (!r.ok) { note.value = errOf(r.data, '解除失败'); return }
  links.value = linksOf(r.data)
  if (props.embedded) await search()
}

/* 确认 / 忽略：有 link_id 改 origin；尚无关联行则按当前维度新建（不删行、不重算） */
const decide = async (item, action) => {
  if (!props.scope || !props.scopeId || deciding.value) return
  deciding.value = item.id
  const r = item.link_id
    ? await api(`/api/space/knowledge/links/${item.link_id}/${action}`, { method: 'POST' })
    : await api('/api/space/knowledge/links', {
        method: 'POST',
        body: JSON.stringify({
          note_id: item.id, target_type: props.scope, target_id: props.scopeId,
          origin: action === 'ignore' ? 'ignored' : 'manual',
        }),
      })
  deciding.value = 0
  if (!r.ok) { note.value = errOf(r.data, action === 'ignore' ? '忽略失败' : '确认失败'); return }
  await search()
}

const decideLink = async (link, action) => {
  const r = await api(`/api/space/knowledge/links/${link.id}/${action}`, { method: 'POST' })
  if (!r.ok) { note.value = errOf(r.data, '操作失败'); return }
  links.value = linksOf(r.data)
  if (props.embedded) await search()
}

/* ---------- 关联视图：二部图（左笔记 / 右关联实体），纯 SVG，不引入库 ---------- */
const ROW = 28
const PAD = 14

const loadGraph = async () => {
  loading.value = true
  note.value = ''
  const r = await api('/api/space/knowledge/overview?limit=8')
  loading.value = false
  if (!r.ok) { note.value = errOf(r.data, '读取关联视图失败'); graph.value = null; return }
  graph.value = r.data
  graphNote.value = `最近 ${r.data.notes || 0} 篇笔记 · ${(r.data.edges || []).length} 条关联`
}

const layout = computed(() => {
  const g = graph.value
  if (!g || !(g.nodes || []).length) return null
  const notes = g.nodes.filter(n => n.type === 'note')
  const others = []
  const seen = new Set()
  for (const n of g.nodes) {
    if (n.type === 'note' || seen.has(n.id)) continue
    seen.add(n.id)
    others.push(n)
  }
  const noteY = new Map(notes.map((n, i) => [n.id, PAD + i * ROW]))
  const otherY = new Map(others.map((n, i) => [n.id, PAD + i * ROW]))
  const edges = (g.edges || [])
    .filter(e => noteY.has(e.source) && otherY.has(e.target))
    .map((e, i) => ({
      i,
      x1: 134, y1: noteY.get(e.source) + 10,
      x2: 210, y2: otherY.get(e.target) + 10,
      w: Math.min(3.2, 0.7 + (Number(e.weight) || 1) * 0.22),
      manual: e.origin === 'manual',
    }))
  return {
    height: Math.max(notes.length, others.length, 1) * ROW + PAD * 2,
    edges,
    orphans: Math.max(0, notes.length - new Set((g.edges || []).map(e => e.source)).size),
    notes: notes.map(n => ({ id: n.id, label: clip(n.label, 8), title: n.label, y: noteY.get(n.id) })),
    others: others.map(n => ({
      id: n.id, y: otherY.get(n.id), type: n.type,
      tag: TYPE_SHORT[n.type] || n.type, label: clip(n.label, 7), title: n.label,
    })),
  }
})

const switchTab = t => {
  tab.value = t
  activeNote.value = null
  links.value = []
  if (t === 'graph') loadGraph()
  else search()
}

onMounted(async () => {
  await loadProjects()
  await search()
})
</script>

<template>
  <aside class="kl-panel" aria-label="知识关联">
    <header class="kl-head">
      <div>
        <h3>知识关联</h3>
        <p class="kl-sub">关键词 + 标签共现 + 同项目共现（无向量检索）</p>
      </div>
      <GlassIconButton class="kl-close" :size="24" :radius="6" title="关闭"
                       aria-label="关闭" @click="emit('close')">×</GlassIconButton>
    </header>

    <template v-if="!embedded">
    <!-- 分段 tab：.on 选中态与胶囊配方由 .kl-tabs 承担，不迁 GlassButton -->
    <div class="kl-tabs">
      <button type="button" :class="{ on: tab === 'topic' }" @click="switchTab('topic')">按主题</button>
      <button type="button" :class="{ on: tab === 'project' }" @click="switchTab('project')">按项目</button>
      <button type="button" :class="{ on: tab === 'graph' }" @click="switchTab('graph')">关联视图</button>
    </div>

    <div v-if="tab !== 'graph'" class="kl-search">
      <template v-if="tab === 'topic'">
        <input v-model="q" type="search" placeholder="搜索关键词，如「番茄钟」「索引」"
               @keydown.enter="search" />
        <GlassButton class="kl-g" :width="52" :height="30" :radius="9"
                     :disabled="!q.trim() || loading" @click="search">搜索</GlassButton>
      </template>
      <template v-else>
        <select v-model.number="projectId" @change="search">
          <option v-for="p in projects" :key="p.id" :value="p.id">{{ p.name }}</option>
        </select>
        <GlassButton class="kl-g" :width="52" :height="30" :radius="9"
                     :disabled="loading" @click="search">推荐</GlassButton>
      </template>
    </div>
    </template>

    <div class="kl-body">
      <div v-if="note" class="kl-error">{{ note }}</div>
      <p v-if="loading" class="kl-hint">查询中…</p>

      <template v-if="tab === 'graph'">
        <p v-if="!loading && graphNote" class="kl-scope">
          {{ graphNote }}
          <span class="kl-terms">左＝笔记，右＝关联实体；线越粗 weight 越高，虚线为人工关联</span>
        </p>
        <p v-if="!loading && !layout" class="kl-hint">
          暂无可视化数据。先在「按主题」或「按项目」里打开一篇笔记，系统会现算并保存自动关联。
        </p>
        <div v-if="layout" class="kl-graph-wrap">
          <svg class="kl-graph" :viewBox="'0 0 352 ' + layout.height" preserveAspectRatio="xMinYMin meet"
               role="img" aria-label="知识关联二部图">
            <line v-for="e in layout.edges" :key="'e' + e.i"
                  :x1="e.x1" :y1="e.y1" :x2="e.x2" :y2="e.y2" :stroke-width="e.w"
                  :class="['kl-edge', { manual: e.manual }]" />
            <g v-for="n in layout.notes" :key="'n' + n.id">
              <rect class="kl-node note" x="6" :y="n.y" width="128" height="20" rx="5" />
              <text class="kl-gtext" x="12" :y="n.y + 13.5">{{ n.label }}<title>{{ n.title }}</title></text>
            </g>
            <g v-for="n in layout.others" :key="'o' + n.type + n.id">
              <rect class="kl-node other" x="210" :y="n.y" width="136" height="20" rx="5" />
              <text class="kl-gtext dim" x="216" :y="n.y + 13.5">{{ n.tag }}·{{ n.label }}<title>{{ n.tag }}：{{ n.title }}</title></text>
            </g>
          </svg>
          <p class="kl-hint">
            节点数 {{ layout.notes.length + layout.others.length }} · 关联数 {{ layout.edges.length }}
            <template v-if="layout.orphans"> · 另有 {{ layout.orphans }} 篇笔记未分析（点为空白不代表无关）</template>。
            权重算法见「按主题」说明，无向量检索。
          </p>
        </div>
      </template>

      <template v-else-if="!activeNote">
        <p v-if="!loading && scope" class="kl-scope">
          {{ scope }} · 命中 {{ total }} 篇
          <span v-if="terms.length" class="kl-terms">关键词：{{ terms.join('、') }}</span>
        </p>
        <p v-if="!loading && !hasResult" class="kl-hint">
          没有找到相关笔记。关联只基于关键词/标签/项目的字面共现，没有命中就是空结果，不会硬凑。
        </p>
        <ul class="kl-list">
          <li v-for="it in items" :key="it.id">
            <!-- 列表行本体（整行卡片点击）：不迁 GlassButton -->
            <button type="button" class="kl-item" @click="openNote(it)">
              <span class="kl-title">{{ it.title }}</span>
              <span class="kl-excerpt">{{ it.excerpt }}</span>
              <span class="kl-meta">
                <b class="kl-weight">{{ it.weight }}</b>
                <span class="kl-src">{{ it.score_source === 'model' ? 'AI 语义' : '词面' }}</span>
                <span class="kl-reason">{{ it.reason || '按项目关键词命中' }}</span>
              </span>
            </button>
            <div v-if="embedded && scope && scopeId" class="kl-decide">
              <GlassButton class="kl-g" plain :width="52" :height="26" :radius="8"
                           :disabled="deciding === it.id" @click="decide(it, 'confirm')">确认</GlassButton>
              <GlassButton class="kl-g" plain :width="52" :height="26" :radius="8"
                           :disabled="deciding === it.id" @click="decide(it, 'ignore')">忽略</GlassButton>
            </div>
          </li>
        </ul>
      </template>

      <template v-else>
        <!-- 文字链式返回钮（无边框 accent 色）：不迁 -->
        <button type="button" class="kl-back" @click="activeNote = null; links = []">‹ 返回结果</button>
        <p class="kl-scope">{{ activeNote.title }}</p>
        <p class="kl-hint">
          关联强度由关键词命中、共享标签、同项目共现累加；「重新分析」会重算并保存，
          人工建立的关联不会被清除。
        </p>
        <div class="kl-ops">
          <GlassButton class="kl-g" plain :width="88" :height="30" :radius="9"
                       :disabled="syncing" @click="resync">
            {{ syncing ? '分析中…' : '重新分析' }}
          </GlassButton>
        </div>
        <p v-if="!links.length" class="kl-hint">这篇笔记暂时没有关联实体。</p>
        <ul class="kl-links">
          <li v-for="l in links" :key="l.id">
            <span class="kl-type">{{ typeLabel(l.target_type) }}</span>
            <span class="kl-link-title">
              {{ l.target_title || '（已删除）' }}
              <em v-if="l.reason" class="kl-reason">{{ l.reason }}</em>
            </span>
            <span class="kl-weight">{{ l.weight }}</span>
            <span class="kl-src">{{ l.source }}</span>
            <template v-if="l.origin === 'manual'">
              <GlassButton class="kl-g" plain :width="52" :height="26" :radius="8"
                           title="解除人工关联" @click="unlink(l)">解除</GlassButton>
            </template>
            <template v-else>
              <GlassButton class="kl-g" plain :width="52" :height="26" :radius="8"
                           title="确认这条关联" @click="decideLink(l, 'confirm')">确认</GlassButton>
              <GlassButton class="kl-g" plain :width="52" :height="26" :radius="8"
                           title="忽略后重算不再推荐" @click="decideLink(l, 'ignore')">忽略</GlassButton>
            </template>
          </li>
        </ul>
      </template>
    </div>
  </aside>
</template>

<style scoped>
.kl-panel {
  position: absolute; top: 0; right: 0; bottom: 0; width: 400px; max-width: 92%;
  display: flex; flex-direction: column;
  /* 盖在对话之上的抽屉：更实一档的玻璃 + 一条 hairline 分界 */
  background: var(--glass-bg-strong); border-left: 1px solid var(--hairline);
  -webkit-backdrop-filter: var(--glass-blur-thin); backdrop-filter: var(--glass-blur-thin);
  box-shadow: var(--gbtn-shadow); z-index: 30;
}
.kl-head {
  display: flex; align-items: flex-start; justify-content: space-between;
  padding: 14px 16px 10px; border-bottom: 1px solid var(--ai-border);
}
.kl-head h3 { margin: 0; font-size: 13.5px; font-weight: 600; }
.kl-sub { margin: 4px 0 0; font-size: 10.5px; color: var(--ai-muted); }
/* vue-bits 迁移（2026-12-08）：关闭钮改 GlassIconButton；字形颜色走 --gl-ink */
.kl-close { --gl-ink: var(--ai-muted); font-size: 15px; line-height: 1; }
.kl-close:hover { --gl-ink: var(--ai-accent); }
.kl-tabs { display: flex; gap: 6px; padding: 10px 16px 0; }
.kl-tabs button {
  padding: 5px 12px; border: 1px solid var(--hairline); border-radius: 999px;
  background: var(--gbtn-bg); color: var(--ai-muted); font-size: 11.5px; cursor: pointer;
}
.kl-tabs button.on { border-color: var(--ai-accent); color: var(--ai-accent); background: var(--ai-accent-soft); }
.kl-search { display: flex; gap: 8px; padding: 10px 16px; }
.kl-search input, .kl-search select {
  flex: 1; min-width: 0; padding: 6px 10px; border: 1px solid var(--hairline);
  border-radius: var(--ai-r-sm); background: var(--gbtn-bg-on); font-size: 12px; color: var(--ai-text); outline: none;
}
.kl-search input:focus, .kl-search select:focus { border-color: var(--ai-accent); }
/* vue-bits 迁移（2026-12-08）：.kl-btn 配方作废，玻璃外观与禁用透明度（.gs-btn:disabled）由 GlassButton 承担 */
.kl-body { flex: 1; min-height: 0; overflow-y: auto; padding: 0 16px 20px; }
.kl-scope { margin: 4px 0 8px; font-size: 11px; color: var(--ai-muted); }
.kl-terms { display: block; margin-top: 2px; }
.kl-hint { margin: 6px 0; font-size: 11px; color: var(--ai-muted); line-height: 1.65; }
.kl-list { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: 7px; }
.kl-item {
  width: 100%; display: flex; flex-direction: column; gap: 3px; padding: 9px 11px;
  border: 1px solid var(--hairline); border-radius: var(--ai-r-sm);
  background: color-mix(in srgb, var(--ink) 4%, transparent); text-align: left; cursor: pointer;
  transition: background .15s;
}
.kl-item:hover { border-color: var(--ai-accent); background: var(--gbtn-bg-hover); }
.kl-title { font-size: 12.5px; font-weight: 600; color: var(--ai-text); }
.kl-excerpt { font-size: 11px; color: var(--ai-muted); line-height: 1.6; }
.kl-meta { display: flex; align-items: center; gap: 6px; }
.kl-weight {
  flex: none; padding: 0 6px; border-radius: 999px; background: var(--ai-accent-soft);
  color: var(--ai-accent); font-size: 10.5px; font-weight: 600;
}
.kl-reason { font-size: 10.5px; color: var(--ai-muted); }
.kl-src {
  flex: none; padding: 0 5px; border-radius: 999px;
  background: color-mix(in srgb, var(--ink) 5%, transparent);
  color: var(--ai-muted); font-size: 10px;
}
.kl-decide { display: flex; gap: 6px; margin-top: 6px; }
.kl-link-title em { display: block; margin-top: 2px; font-style: normal; }
.kl-back {
  margin: 6px 0 4px; padding: 3px 8px; border: 0; border-radius: var(--ai-r-sm);
  background: none; color: var(--ai-accent); font-size: 11.5px; cursor: pointer;
}
.kl-ops { display: flex; gap: 8px; margin: 8px 0; }
.kl-links { list-style: none; margin: 6px 0 0; padding: 0; display: flex; flex-direction: column; gap: 6px; }
.kl-links li {
  display: flex; align-items: center; gap: 7px; padding: 7px 10px;
  border: 1px solid var(--hairline); border-radius: var(--ai-r-sm);
  background: color-mix(in srgb, var(--ink) 4%, transparent);
  font-size: 11.5px;
}
.kl-type {
  flex: none; padding: 1px 6px; border-radius: 999px;
  background: color-mix(in srgb, var(--ink) 5%, transparent);
  color: var(--ai-muted); font-size: 10px;
}
.kl-link-title { flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; color: var(--ai-text); }
.kl-auto { flex: none; font-size: 10px; color: var(--ai-muted); }
/* vue-bits 迁移（2026-12-08）：.kl-del 配方作废（行内微钮改 GlassButton plain 52×26） */
.kl-graph-wrap { padding: 4px 0 8px; }
.kl-graph { width: 100%; height: auto; display: block; overflow: visible; }
.kl-edge { stroke: var(--ai-accent); stroke-opacity: .38; }
.kl-edge.manual { stroke: var(--ai-warn); stroke-opacity: .75; stroke-dasharray: 3 3; }
.kl-node.note { fill: var(--ai-accent-soft); stroke: var(--ai-accent); stroke-width: .6; }
.kl-node.other { fill: color-mix(in srgb, var(--ink) 6%, transparent); stroke: var(--ai-border); stroke-width: .8; }
.kl-gtext { font-size: 10px; fill: var(--ai-text); }
.kl-gtext.dim { fill: var(--ai-muted); }
.kl-error {
  padding: 8px 10px; margin: 8px 0; border-radius: var(--ai-r-sm);
  border: 1px solid color-mix(in srgb, var(--ai-danger) 35%, var(--hairline));
  background: color-mix(in srgb, var(--ai-danger) 10%, transparent);
  color: var(--ai-danger); font-size: 11.5px;
}

@media (max-width: 768px) {
  .kl-panel { width: 100%; max-width: 100%; }
}
</style>
