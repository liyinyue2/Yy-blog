<script setup>
/**
 * AI 对话（AI 中心重设计 v2 + P2.5 执行过程可视化）
 *
 * 状态机只由真实 SSE 事件驱动，不伪造进度：
 *   thinking（请求已发出，等首个 token）→ tool_running（tool_call）→ composing（tool_result 收齐）
 *   → action 等待确认 → streaming（正文增量）→ completed / failed / interrupted
 * 「思考内容」无法从上游获取，所以只写「等待模型响应」，不写「正在分析第 N 步」。
 *
 * P2.5 新增：阶段序列（可折叠）、工具卡一行摘要 + 可展开明细、
 * 周报复盘抽屉（WeeklyReportPanel）、知识关联抽屉（KnowledgeLinks）。
 * 入口都在对话头部工具条，不改 SpaceShell 的导航结构。
 */
import { computed, nextTick, onBeforeUnmount, onMounted, ref } from 'vue'
import { api, asList, errOf } from '../api/client'
import { confirmAsk } from '../composables/useConfirm'
import { assistant } from '../assistant/status'
import KnowledgeLinks from './KnowledgeLinks.vue'
import WeeklyReportPanel from './WeeklyReportPanel.vue'

const convs = ref([])
const current = ref(null)
const messages = ref([])
const input = ref('')
const note = ref('')
const sending = ref(false)
const collapsed = ref(false)
const drawer = ref(false)
const listEl = ref(null)
const taEl = ref(null)
const panel = ref('')          // '' | 'report' | 'knowledge'
let controller = null

/* ---------- 历史会话：今天 / 最近 7 天 / 更早 ---------- */
const dayKey = d => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`
const groupedConvs = computed(() => {
  const today = [], week = [], older = []
  const now = new Date()
  const weekStart = new Date(now.getFullYear(), now.getMonth(), now.getDate() - 6).getTime()
  for (const c of convs.value) {
    const day = (c.updated_at || '').slice(0, 10)
    const t = day ? new Date(day + 'T12:00:00').getTime() : 0
    if (day === dayKey(now)) today.push(c)
    else if (t >= weekStart) week.push(c)
    else older.push(c)
  }
  return [
    { label: '今天', items: today },
    { label: '最近 7 天', items: week },
    { label: '更早', items: older },
  ].filter(g => g.items.length)
})

const loadConvs = async () => {
  const r = await api('/api/space/ai/conversations')
  if (!r.ok) { note.value = errOf(r.data, '读取会话失败'); return }
  convs.value = asList(r.data)
  if (!current.value && convs.value.length) await open(convs.value[0])
}
const open = async c => {
  current.value = c
  drawer.value = false
  const r = await api(`/api/space/ai/conversations/${c.id}/messages`)
  messages.value = (r.ok ? asList(r.data) : []).map(m => ({
    ...m,
    phase: m.role === 'assistant' ? 'completed' : undefined,
    flowOpen: false,
    flowTouched: false,
    endedAt: 0,
    tools: (m.tools || []).map(t => ({ ...t, preview: t.preview || '', open: false })),
    actions: (m.actions || []).map(a => hydrateAction(a)),
  }))
  await scroll(true)
}
const create = async () => {
  const r = await api('/api/space/ai/conversations', { method: 'POST', body: JSON.stringify({ title: '新的对话' }) })
  if (!r.ok) { note.value = errOf(r.data, '新建会话失败'); return }
  await loadConvs()
  const made = convs.value.find(c => c.id === r.data.id)
  if (made) await open(made)
  collapsed.value = false
  await nextTick()
  taEl.value?.focus()
}
const remove = async c => {
  if (!(await confirmAsk({ title: '删除对话', text: `删除「${c.title || '未命名'}」及其消息？`, ok: '删除' }))) return
  const r = await api('/api/space/ai/conversations/' + c.id, { method: 'DELETE' })
  if (!r.ok) { note.value = errOf(r.data, '删除失败'); return }
  if (current.value && current.value.id === c.id) { current.value = null; messages.value = [] }
  await loadConvs()
}

/* ---------- 欢迎态快捷建议（对应真实只读工具） ---------- */
const SUGGESTIONS = [
  { label: '查询我的待办', text: '我现在还有哪些待办没完成？' },
  { label: '分析我的项目进度', text: '分析一下我各个项目当前的状态和进度' },
  { label: '本周复盘', text: '帮我复盘这一周：任务完成情况、专注时长和计划执行表现，并给出改进建议' },
  { label: '找回以前的笔记', text: '我以前记过关于番茄钟的笔记吗？' },
]
const useSuggestion = s => { input.value = s.text; send() }

/* ---------- 滚动与输入 ---------- */
/* 用户主动向上滚动时，暂停自动跟随；重新滚到底后恢复 */
let userScrolledUp = false
const atBottom = el => el.scrollHeight - el.scrollTop - el.clientHeight < 24

const onListScroll = () => {
  const el = listEl.value
  if (!el) return
  // 只要用户把它滚离底部就认为"想看历史"，暂停自动贴底
  userScrolledUp = !atBottom(el)
}

const scroll = async (force = false) => {
  await nextTick()
  const el = listEl.value
  if (!el) return
  // 流式输出中（force=false 的调用都来自 delta），若用户没主动上滚，始终贴底
  if (force || !userScrolledUp) el.scrollTop = el.scrollHeight
}
const autosize = () => {
  const el = taEl.value
  if (!el) return
  el.style.height = 'auto'
  el.style.height = Math.min(el.scrollHeight, 160) + 'px'
}
const fmtMs = ms => (!ms ? '' : ms < 1000 ? `${ms}ms` : `${(ms / 1000).toFixed(1)}s`)

/* ---------- 工具名 → 人话动词 ---------- */
const TOOL_VERB = {
  search_space: '正在跨库搜索', list_todos: '正在查询待办', list_projects: '正在读取项目',
  list_pomodoro: '正在读取专注记录', list_files: '正在读取文件列表',
  focus_summary: '正在统计专注时长',
  get_plan_details: '正在读取计划结构', get_plan_progress: '正在计算计划进度',
  get_phase_tasks: '正在读取阶段任务',
  get_weekly_report: '正在统计周报数据', find_related_knowledge: '正在检索关联笔记',
  create_project: '正在生成项目提案', create_todo: '正在生成待办提案',
  create_project_with_todos: '正在生成项目与待办提案', update_todo: '正在生成修改提案',
  create_note: '正在生成笔记提案', log_pomodoro: '正在生成专注记录提案',
  create_learning_plan: '正在生成学习计划提案',
}
const verbOf = t => TOOL_VERB[t] || `正在调用 ${t}`

/* ---------- 工具卡一行摘要：只拼真实入参，不猜测 ---------- */
const argSummary = t => {
  const a = (t && t.args) || {}
  const keys = Object.keys(a)
  if (!keys.length) return ''
  const one = k => {
    const v = a[k]
    if (v === '' || v === null || v === undefined) return ''
    if (typeof v === 'object') return ''
    return `${k}=${String(v).slice(0, 28)}`
  }
  const parts = keys.map(one).filter(Boolean).slice(0, 3)
  const hidden = keys.length - parts.length
  return parts.join(' · ') + (hidden > 0 ? ` · +${hidden}` : '')
}

/* ---------- 工具结果一行摘要：压平空白并限长，完整内容在展开区 ---------- */
const briefOf = t => {
  const s = String(t.preview || '').replace(/\s+/g, ' ').trim()
  if (!s) return t.ok === false ? '（失败，无返回）' : '（空结果）'
  return s.length > 120 ? s.slice(0, 120) + '…' : s
}

/* ---------- 阶段序列：每种状态都来自真实事件 ---------- */
const LIVE_PHASES = ['thinking', 'tool_running', 'composing']
const isLive = m => LIVE_PHASES.includes(m && m.phase)
const msOf = m => {
  if (!m || !m.startedAt) return 0
  return (m.endedAt || nowTick.value) - m.startedAt
}

const stageList = m => {
  if (!m || m.role !== 'assistant') return []
  const out = [{ key: 'request', label: '已发出请求', state: 'done' }]
  const stalled = m.phase === 'failed' || m.phase === 'interrupted'

  if (m.phase === 'thinking') {
    out.push({ key: 'wait', label: '等待模型响应（首个 token）', state: 'running',
               note: `${(msOf(m) / 1000).toFixed(1)}s` })
  }
  for (const t of m.tools || []) {
    const state = t.ok === null ? (stalled ? 'stopped' : 'running')
      : t.pending ? 'waiting' : t.ok ? 'ok' : 'failed'
    out.push({
      key: 'tool:' + t.id,
      label: state === 'running' ? `调用工具 ${t.name}`
        : state === 'waiting' ? `工具返回 ${t.name} · 待确认`
        : `工具返回 ${t.name}`,
      state,
      note: t.ok === null ? (state === 'stopped' ? '未完成' : '调用中')
        : state === 'waiting' ? '未写入' : fmtMs(t.ms) || '完成',
    })
  }
  if (m.phase === 'composing') out.push({ key: 'compose', label: '整理结果', state: 'running' })
  if ((m.actions || []).some(a => a.status === 'pending')) {
    out.push({ key: 'confirm', label: '等待你确认执行', state: 'waiting' })
  }
  if (m.phase === 'streaming') out.push({ key: 'stream', label: '生成回复', state: 'running' })
  if (m.phase === 'completed') out.push({ key: 'end', label: '已完成', state: 'ok' })
  if (m.phase === 'failed') out.push({ key: 'end', label: '执行失败', state: 'failed' })
  if (m.phase === 'interrupted') out.push({ key: 'end', label: '已中断', state: 'stopped' })
  return out
}

const flowState = m => {
  if (m.phase === 'failed') return 'failed'
  if (m.phase === 'interrupted') return 'stopped'
  if (m.phase === 'completed') return 'ok'
  if (isLive(m)) return 'running'
  return 'idle'
}

const flowSummary = m => {
  const tools = (m.tools || []).length
  const tail = tools ? ` · ${tools} 次工具调用` : ''
  if (m.phase === 'failed') return '执行过程 · 失败' + tail
  if (m.phase === 'interrupted') return '执行过程 · 已中断' + tail
  if (m.phase === 'completed') return `执行过程${tail} · ${fmtMs(m.ms || msOf(m))}`
  if (m.phase === 'thinking') return `执行过程 · 等待模型响应 ${(msOf(m) / 1000).toFixed(1)}s`
  if (m.phase === 'tool_running') return `执行过程 · 调用工具${tail}`
  if (m.phase === 'composing') return '执行过程 · 整理结果'
  if (m.phase === 'streaming') return `执行过程${tail}`
  return '执行过程'
}

const toggleFlow = m => { m.flowOpen = !m.flowOpen; m.flowTouched = true }

/* ---------- 轻量 Markdown：先转义再处理常见块级/行内语法，不引入第三方库 ---------- */
const escapeHtml = s => String(s).replace(/[&<>"']/g,
  c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]))
const md = text => {
  if (!text) return ''
  const src = escapeHtml(text)
  const out = []
  let list = [], code = []
  const flushList = () => { if (list.length) { out.push(`<ul>${list.join('')}</ul>`); list = [] } }
  const flushCode = () => { if (code.length) { out.push(`<pre><code>${code.join('\n')}</code></pre>`); code = [] } }
  for (const line of src.split('\n')) {
    if (/^\s*```/.test(line)) { flushList(); code.length ? flushCode() : code.push(''); continue }
    if (code.length && code[0] === '') { code = [line]; continue }
    if (code.length) { code.push(line); continue }
    if (/^###\s/.test(line)) { flushList(); out.push(`<h4>${line.slice(4)}</h4>`); continue }
    if (/^##\s/.test(line)) { flushList(); out.push(`<h3>${line.slice(3)}</h3>`); continue }
    if (/^#\s/.test(line)) { flushList(); out.push(`<h2>${line.slice(2)}</h2>`); continue }
    if (/^\s*[-*]\s/.test(line)) { list.push(`<li>${line.replace(/^\s*[-*]\s/, '')}</li>`); continue }
    flushList()
    if (!line.trim()) continue
    out.push(`<p>${line}</p>`)
  }
  flushList(); flushCode()
  return out.join('').replace(/\*\*(.+?)\*\*/g, '<strong>$1</strong>')
                     .replace(/`([^`]+)`/g, '<code>$1</code>')
}

/* ---------- 确认卡：操作预览 + 过期倒计时 ---------- */
const nowTick = ref(Date.now())
let ticker = null
const ensureTicker = () => {
  if (ticker) return
  ticker = setInterval(() => {
    nowTick.value = Date.now()
    // 只要还有"正在跑的一轮"或"待确认的动作"，计时器就要继续走
    const anyLive = sending.value || messages.value.some(m => isLive(m))
    const anyPending = messages.value.some(m => (m.actions || []).some(a => a.status === 'pending'))
    if (!anyLive && !anyPending) { clearInterval(ticker); ticker = null }
  }, 1000)
}
const hydrateAction = a => {
  const item = { ...a, open: false }
  if (item.status === 'pending' && item.expires_in != null) {
    item.expiresAt = Date.now() + item.expires_in * 1000
  }
  return item
}
const actionLeft = a => {
  if (a.status !== 'pending' || !a.expiresAt) return null
  const left = Math.max(0, Math.round((a.expiresAt - nowTick.value) / 1000))
  if (left === 0 && a.status === 'pending') a.status = 'expired'
  return left
}
const fmtLeft = s => (s == null ? '' : s >= 60 ? `${Math.floor(s / 60)} 分 ${s % 60} 秒` : `${s} 秒`)

/** 写入摘要：阶段/目标/周期只是计划信息，不计入写入数量 */
const summaryText = a => {
  const s = a && a.summary
  if (!s) return a && a.ops && a.ops.length ? `共 ${a.ops.length} 项操作` : ''
  const parts = []
  if (s.projects) parts.push(`${s.projects} 个项目`)
  if (s.todos) parts.push(s.phases ? `${s.todos} 条待办（${s.phases} 个阶段）` : `${s.todos} 条待办`)
  else if (s.phases) parts.push(`${s.phases} 个阶段`)
  if (s.others) parts.push(`${s.others} 项其他变更`)
  if (!parts.length) return `共 ${s.writes} 项写入`
  return `共 ${s.writes} 项写入：${parts.join('、')}`
}

const confirmAction = async a => {
  if (a.status !== 'pending') return
  a.status = 'executing'; a.stateText = '执行中…'
  const r = await api(`/api/space/ai/actions/${a.id}/confirm`, { method: 'POST' })
  if (!r.ok) { a.status = 'failed'; a.stateText = errOf(r.data, '执行失败'); return }
  a.status = r.data.ok ? 'done' : 'failed'
  a.stateText = (r.data.ok ? '已执行：' : '执行失败：') + (r.data.result || '')
  a.result = r.data.result || ''
}
const cancelAction = async a => {
  if (a.status !== 'pending') return
  const r = await api(`/api/space/ai/actions/${a.id}/cancel`, { method: 'POST' })
  if (!r.ok) { a.stateText = errOf(r.data, '取消失败'); return }
  a.status = 'cancelled'; a.stateText = '已取消，未做任何修改'
}

/* ---------- 发送与 SSE 状态机 ---------- */
const abortPendingTools = reply => {
  for (const t of reply.tools || []) {
    if (t.ok === null) { t.ok = false; t.aborted = true; t.ms = 0 }
  }
}
const send = async () => {
  const text = input.value.trim()
  if (!text || sending.value) return
  if (!current.value) await create()
  if (!current.value) return
  sending.value = true
  assistant.listening()
  note.value = ''
  userScrolledUp = false
  input.value = ''
  autosize()
  messages.value.push({ role: 'user', content: text })
  const reply = {
    role: 'assistant', content: '', tools: [], actions: [],
    phase: 'thinking', startedAt: Date.now(), endedAt: 0,
    flowOpen: true, flowTouched: false,
  }
  messages.value.push(reply)
  ensureTicker()
  await scroll(true)
  try {
    controller = new AbortController()
    assistant.thinking()
    const res = await fetch('/api/space/ai/chat', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', Authorization: 'Bearer ' + (sessionStorage.getItem('admin-access') || '') },
      body: JSON.stringify({ conversation_id: current.value.id, content: text }),
      signal: controller.signal,
    })
    if (!res.ok) {
      const data = await res.json().catch(() => ({}))
      reply.error = data.detail || data.error || `请求失败（${res.status}）`
      reply.errorKind = 'http'
      reply.errorCfg = res.status === 503
      reply.phase = 'failed'
      return
    }
    const reader = res.body.getReader()
    const dec = new TextDecoder()
    let buf = '', sawDone = false
    while (true) {
      const { value, done } = await reader.read()
      if (done) break
      buf += dec.decode(value, { stream: true })
      const lines = buf.split('\n')
      buf = lines.pop()
      for (const line of lines) {
        if (!line.startsWith('data: ')) continue
        const raw = line.slice(6).trim()
        if (raw === '[DONE]') { sawDone = true; continue }
        try {
          const evt = JSON.parse(raw)
          if (evt.type === 'tool_call') {
            if (!reply.tools.some(t => t.id === evt.id)) {
              reply.tools.push({ id: evt.id, name: evt.name, args: evt.args || {}, ok: null, ms: 0, preview: '', open: false })
            }
            reply.phase = 'tool_running'
            assistant.thinking()
            await scroll()
          } else if (evt.type === 'tool_result') {
            const item = reply.tools.find(t => t.id === evt.id)
            if (item) {
              item.ok = evt.ok; item.ms = evt.duration_ms || 0
              item.preview = evt.preview || ''; item.pending = !!evt.pending
            }
            if (reply.tools.length && reply.tools.every(t => t.ok !== null)) reply.phase = 'composing'
            await scroll()
          } else if (evt.type === 'action_required' || evt.type === 'action_confirmation_required') {
            if (!reply.actions.some(a => a.id === evt.action_id)) {
              reply.actions.push(hydrateAction({
                id: evt.action_id, tool: evt.tool, message: evt.message, ops: evt.ops || [],
                summary: evt.summary || null,
                status: 'pending', stateText: '', result: '', expires_in: evt.expires_in,
              }))
              ensureTicker()
            }
            assistant.thinking()
            await scroll()
          } else if (evt.type === 'error') {
            reply.error = evt.message || '模型服务不可用'
            reply.errorKind = evt.kind || 'upstream'
            reply.errorCfg = evt.kind === 'config'
            reply.phase = 'failed'
            assistant.error()
            abortPendingTools(reply)
            await scroll()
          } else if (evt.type === 'notice') {
            reply.notice = evt.text || ''
            await scroll()
          } else if (evt.delta) {
            reply.content += evt.delta
            reply.phase = 'streaming'
            assistant.pulse()
            await scroll()
          }
        } catch { /* 忽略非 JSON 心跳 */ }
      }
    }
    if (reply.phase === 'failed') {
      /* 已按错误态渲染 */
    } else if (!sawDone) {
      reply.phase = 'interrupted'
      reply.notice = (reply.notice ? reply.notice + '\n' : '') + '连接提前结束，本次回复可能不完整。'
      assistant.interrupted()
      abortPendingTools(reply)
    } else {
      reply.phase = 'completed'
      assistant.success()
      reply.ms = Date.now() - reply.startedAt
    }
  } catch (e) {
    if (e?.name === 'AbortError') {
      reply.phase = 'interrupted'; reply.notice = '已停止生成。'; assistant.interrupted()
    } else {
      reply.phase = 'failed'
      reply.error = reply.error || `连接中断：${e?.message || '网络异常'}`
      assistant.error()
    }
    abortPendingTools(reply)
  } finally {
    controller = null
    sending.value = false
    reply.endedAt = reply.endedAt || Date.now()
    // 本轮结束：用户没手动展开过就自动收起阶段序列，避免长会话里堆一屏过程
    if (!reply.flowTouched) reply.flowOpen = false
    await loadConvs()
    // 生成完成后仍应停在最新内容处；focus 用 preventScroll 避免浏览器跳滚
    userScrolledUp = false
    await scroll(true)
    taEl.value?.focus({ preventScroll: true })
  }
}
const stop = () => controller?.abort()

onMounted(loadConvs)
onBeforeUnmount(() => {
  controller?.abort()
  if (ticker) { clearInterval(ticker); ticker = null }
})
</script>

<template>
  <section class="ai-page">
    <div class="ai-page-inner" :class="{ 'is-collapsed': collapsed }">
      <!-- 历史会话（移动端为抽屉） -->
      <aside class="conv-panel" :class="{ open: drawer }">
        <div class="conv-head">
          <template v-if="!collapsed">
            <h2>AI 对话</h2>
            <button type="button" class="icon-btn" title="收起历史" @click="collapsed = true; drawer = false">‹</button>
          </template>
          <button v-else type="button" class="icon-btn" title="展开历史" @click="collapsed = false">›</button>
        </div>

        <template v-if="!collapsed">
          <button type="button" class="new-conv" @click="create">
            <span class="plus">＋</span> 新建对话
          </button>
          <div class="conv-list">
            <div v-for="g in groupedConvs" :key="g.label" class="conv-group">
              <p class="conv-group-label">{{ g.label }}</p>
              <div v-for="c in g.items" :key="c.id" class="conv-row">
                <button type="button" class="conv-item"
                        :class="{ on: current && current.id === c.id }" @click="open(c)">
                  <span class="conv-title">{{ c.title || '未命名' }}</span>
                  <span class="conv-time">{{ (c.updated_at || '').slice(5, 16).replace('T', ' ') }}</span>
                </button>
                <button type="button" class="conv-del" title="删除对话" aria-label="删除对话" @click="remove(c)">×</button>
              </div>
            </div>
            <p v-if="!convs.length" class="conv-empty">还没有对话</p>
          </div>
        </template>
      </aside>
      <div v-if="drawer" class="drawer-mask" @click="drawer = false"></div>

      <!-- 对话主体 -->
      <section class="chat-panel">
        <div class="chat-bar">
          <button type="button" class="g-btn--sm drawer-btn" @click="drawer = !drawer">历史</button>
          <span class="chat-title">{{ current ? (current.title || '未命名') : 'AI 对话' }}</span>
          <div class="chat-bar-ops">
            <button type="button" class="bar-btn" :class="{ on: panel === 'report' }"
                    @click="panel = panel === 'report' ? '' : 'report'">周报</button>
            <button type="button" class="bar-btn" :class="{ on: panel === 'knowledge' }"
                    @click="panel = panel === 'knowledge' ? '' : 'knowledge'">知识关联</button>
          </div>
        </div>

        <div ref="listEl" class="chat-scroll ai-msgs" @scroll.passive="onListScroll">
          <div class="chat-thread">
            <!-- 欢迎态 -->
            <div v-if="!messages.length" class="chat-welcome">
              <h3>有什么任务需要我帮你处理？</h3>
              <p>描述你的目标，我会结合 Y's Space 的实际数据协助你。</p>
              <div class="sug-list">
                <button v-for="s in SUGGESTIONS" :key="s.label" type="button" class="sug"
                        :disabled="sending" @click="useSuggestion(s)">{{ s.label }}</button>
              </div>
            </div>

            <div v-for="(m, i) in messages" :key="i" class="ai-msg" :class="m.role">
              <div class="ai-body">
                <!-- 执行过程：阶段序列（只呈现真实状态，可折叠） -->
                <div v-if="m.role === 'assistant'" class="ai-flow" :class="flowState(m)">
                  <button type="button" class="flow-head" @click="toggleFlow(m)">
                    <span class="flow-dot" aria-hidden="true"></span>
                    <span class="flow-text">{{ flowSummary(m) }}</span>
                    <span class="flow-caret" :class="{ open: m.flowOpen }" aria-hidden="true">›</span>
                  </button>
                  <ol v-if="m.flowOpen" class="flow-list">
                    <li v-for="s in stageList(m)" :key="s.key" :class="s.state">
                      <span class="flow-pip" aria-hidden="true"></span>
                      <span class="flow-label">{{ s.label }}</span>
                      <span v-if="s.note" class="flow-note">{{ s.note }}</span>
                    </li>
                  </ol>
                </div>

                <!-- 工具状态卡：名称 + 一行摘要，展开看参数与结果 -->
                <ul v-if="m.tools && m.tools.length" class="ai-trace">
                  <li v-for="t in m.tools" :key="t.id"
                      :class="t.ok === null ? 'running' : t.pending ? 'waiting' : t.ok ? 'ok' : 'failed'">
                    <button type="button" class="trace-head" @click="t.open = !t.open">
                      <span class="trace-spin" aria-hidden="true"></span>
                      <span class="trace-name">{{ t.name }}</span>
                      <span class="trace-state">
                        {{ t.ok === null ? verbOf(t.name)
                           : t.pending ? '待确认（未写入）'
                           : t.ok ? '完成' : (t.aborted ? '已中断' : '失败') }}
                        <template v-if="t.ok !== null && t.ms"> · {{ fmtMs(t.ms) }}</template>
                      </span>
                      <span class="trace-caret" :class="{ open: t.open }" aria-hidden="true">›</span>
                    </button>
                    <p v-if="!t.open" class="trace-brief">
                      <span class="brief-k">{{ t.ok === null ? '参数' : '结果' }}</span>
                      <span class="brief-v">{{ t.ok === null ? (argSummary(t) || '（无参数）') : briefOf(t) }}</span>
                    </p>
                    <div v-else class="trace-detail">
                      <p><em>参数</em>{{ t.args && Object.keys(t.args).length ? JSON.stringify(t.args) : '（无）' }}</p>
                      <p v-if="t.preview"><em>结果</em>{{ t.preview }}</p>
                      <p v-else-if="t.ok === null" class="dim">执行中…</p>
                      <p v-else class="dim">（无返回内容）</p>
                      <p v-if="t.ok !== null" class="dim trace-cut">
                        结果摘要由服务端截断（前 160 字符），完整返回见审计表 ai_tool_calls。
                      </p>
                    </div>
                  </li>
                </ul>

                <div v-if="m.content" class="bubble" :class="m.role === 'user' ? 'user-bubble' : 'ai-bubble'"
                     :data-streaming="m.phase === 'streaming' ? '1' : undefined"
                     v-html="md(m.content)"></div>

                <div v-if="m.notice" class="ai-notice">{{ m.notice }}</div>
                <div v-if="m.error" class="ai-error">
                  <span>{{ m.error }}</span>
                  <router-link v-if="m.errorCfg" class="error-link" to="/space/ai/config">
                    去「AI 模型配置」检查 →
                  </router-link>
                </div>

                <!-- 两阶段确认卡 -->
                <div v-for="a in (m.actions || [])" :key="a.id" class="ai-action" :class="a.status">
                  <p class="action-head">AI 准备执行以下操作</p>
                  <p v-if="a.message" class="action-msg">{{ a.message }}</p>
                  <ul v-if="a.ops && a.ops.length" class="action-ops-list">
                    <li v-for="(op, oi) in a.ops" :key="oi" :class="{ 'op-phase': op.type === 'plan_phase' }">
                      <b>{{ op.label || op.type }}</b>
                      <span v-if="op.name">：{{ op.name }}</span>
                      <span v-else-if="op.title">：{{ op.title }}</span>
                      <span v-if="op.priority_label" class="op-tag"
                            :class="'op-tag--' + (op.priority === 2 ? 'urgent' : op.priority === 1 ? 'important' : 'normal')">优先级 {{ op.priority_label }}</span>
                      <span v-if="op.due" class="op-tag">截止 {{ op.due }}</span>
                      <span v-if="op.project_id" class="op-tag">项目 #{{ op.project_id }}</span>
                      <span v-if="op.days" class="op-tag">{{ op.days }}</span>
                      <span v-if="op.objective" class="op-sub">目标：{{ op.objective }}</span>
                      <span v-if="op.deliverable" class="op-sub">成果：{{ op.deliverable }}</span>
                    </li>
                  </ul>
                  <p v-if="summaryText(a)" class="action-count">{{ summaryText(a) }}</p>
                  <div v-if="a.status === 'pending'" class="action-ops">
                    <button type="button" class="g-btn--sm g-btn--primary" @click="confirmAction(a)">确认执行</button>
                    <button type="button" class="g-btn--sm" @click="cancelAction(a)">取消</button>
                    <span class="action-ttl">有效期 {{ fmtLeft(actionLeft(a)) }}</span>
                  </div>
                  <p v-else class="action-state">
                    {{ a.status === 'executing' ? (a.stateText || '执行中…')
                       : a.status === 'done' ? '已执行完成'
                       : a.status === 'cancelled' ? (a.stateText || '已取消')
                       : a.status === 'expired' ? '操作已过期，未执行；如需继续请重新发起'
                       : (a.stateText || '执行失败') }}
                  </p>
                </div>

                <p v-if="m.phase === 'completed' && m.ms" class="ai-meta">
                  本次回复耗时 {{ fmtMs(m.ms) }}<template v-if="m.tools && m.tools.length"> · {{ m.tools.length }} 次工具调用</template>
                </p>
              </div>
            </div>
          </div>
        </div>

        <!-- 输入区固定在底部 -->
        <div class="composer-wrap">
          <form class="composer" @submit.prevent="send">
            <textarea ref="taEl" v-model="input" rows="1" placeholder="输入消息，回车发送…"
                      :disabled="sending" @input="autosize" @keydown="e => {
                        if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); send() }
                      }"></textarea>
            <button v-if="sending" type="button" class="send-btn stop" title="停止生成" @click="stop">停止</button>
            <button v-else type="submit" class="send-btn" :disabled="!input.trim()">发送</button>
          </form>
          <p class="composer-hint">Enter 发送 · Shift + Enter 换行</p>
        </div>

        <!-- 周报 / 知识关联抽屉（不改 SpaceShell 的导航结构） -->
        <WeeklyReportPanel v-if="panel === 'report'" @close="panel = ''" />
        <KnowledgeLinks v-if="panel === 'knowledge'" @close="panel = ''" />
      </section>
    </div>
    <p v-if="note" class="page-note">{{ note }}</p>
  </section>
</template>

<style scoped>
.ai-page { height: calc(100vh - 97px); min-height: 520px; background: var(--ai-bg); }
.ai-page-inner {
  width: 100%; margin: 0; padding: 16px 20px;
  display: grid; grid-template-columns: 240px minmax(0, 1fr); gap: 14px;
  height: 100%;
  transition: grid-template-columns .18s ease;
}
.ai-page-inner.is-collapsed { grid-template-columns: 56px minmax(0, 1fr); }

/* ---------- 历史栏 ---------- */
.conv-panel {
  min-height: 0; display: flex; flex-direction: column;
  background: var(--ai-card); border: 1px solid var(--ai-border);
  border-radius: var(--ai-r-lg); overflow: hidden;
}
.conv-head {
  height: 48px; padding: 0 14px; display: flex; align-items: center; justify-content: space-between;
  border-bottom: 1px solid var(--ai-border);
}
.conv-head h2 { margin: 0; font-size: 13.5px; font-weight: 600; color: var(--ai-text); }
.icon-btn {
  width: 26px; height: 26px; border-radius: var(--ai-r-sm); border: 1px solid transparent;
  background: none; color: var(--ai-muted); font-size: 17px; line-height: 1; cursor: pointer;
}
.icon-btn:hover { background: var(--ai-bg); border-color: var(--ai-border); }
.is-collapsed .conv-head { justify-content: center; padding: 0; }
.new-conv {
  margin: 12px 12px 8px; padding: 8px 12px;
  border: 1px solid var(--ai-border); border-radius: var(--ai-r-sm);
  background: #fff; color: var(--ai-text); font-size: 12.5px; cursor: pointer;
}
.new-conv:hover { border-color: var(--ai-accent); color: var(--ai-accent); }
.plus { font-size: 14px; margin-right: 4px; }
.conv-list { flex: 1; overflow-y: auto; padding: 4px 8px 12px; }
.conv-group-label {
  margin: 12px 8px 6px; font-size: 10.5px; letter-spacing: .1em;
  color: var(--ai-muted); font-weight: 600;
}
.conv-row { position: relative; }
.conv-item {
  width: 100%; display: flex; flex-direction: column; gap: 2px;
  padding: 9px 26px 9px 10px; border: 0; border-radius: var(--ai-r-sm); background: none;
  text-align: left; cursor: pointer; transition: background .14s;
}
.conv-item:hover { background: var(--ai-bg); }
.conv-item.on { background: var(--ai-accent-soft); }
.conv-item.on .conv-title { color: var(--ai-accent); font-weight: 600; }
.conv-title {
  font-size: 12.5px; color: var(--ai-text); overflow: hidden;
  text-overflow: ellipsis; white-space: nowrap; max-width: 100%;
}
.conv-time { font-size: 10.5px; color: var(--ai-muted); }
.conv-del {
  position: absolute; right: 6px; top: 50%; transform: translateY(-50%);
  width: 20px; height: 20px; border: 0; border-radius: 6px; background: none;
  color: var(--ai-muted); font-size: 14px; line-height: 1; cursor: pointer; opacity: 0;
}
.conv-row:hover .conv-del { opacity: 1; }
.conv-del:hover { background: #FFF1F0; color: var(--ai-danger); }
.conv-empty { padding: 8px 10px; font-size: 12px; color: var(--ai-muted); }
.drawer-mask { display: none; }

/* ---------- 对话主体 ---------- */
.chat-panel {
  position: relative;
  min-height: 0; display: flex; flex-direction: column;
  background: var(--ai-card); border: 1px solid var(--ai-border);
  border-radius: var(--ai-r-lg); overflow: hidden;
}
.chat-bar {
  display: flex; align-items: center; gap: 10px;
  padding: 8px 14px; border-bottom: 1px solid var(--ai-border);
}
.drawer-btn { display: none; }
.chat-bar-ops { margin-left: auto; display: flex; gap: 6px; }
.bar-btn {
  padding: 4px 11px; border: 1px solid var(--ai-border); border-radius: 999px;
  background: #fff; color: var(--ai-muted); font-size: 11.5px; cursor: pointer;
  transition: border-color .15s, color .15s, background .15s;
}
.bar-btn:hover { border-color: var(--ai-accent); color: var(--ai-accent); }
.bar-btn.on { border-color: var(--ai-accent); color: var(--ai-accent); background: var(--ai-accent-soft); }
.chat-title { font-size: 12.5px; color: var(--ai-muted); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.chat-scroll { flex: 1; min-height: 0; overflow-y: auto; padding: 26px 0 16px; }
.chat-thread {
  max-width: 820px; margin: 0 auto; padding: 4px 28px 8px;
  display: flex; flex-direction: column; gap: 20px;
}

/* 欢迎态 */
.chat-welcome { margin: 12vh auto 0; max-width: 560px; text-align: center; padding: 0 8px; }
.chat-welcome h3 { margin: 0 0 8px; font-size: 19px; font-weight: 600; color: var(--ai-text); }
.chat-welcome p { margin: 0 0 20px; font-size: 13px; color: var(--ai-muted); }
.sug-list { display: flex; flex-wrap: wrap; gap: 8px; justify-content: center; }
.sug {
  padding: 8px 14px; border: 1px solid var(--ai-border); border-radius: 999px;
  background: #fff; color: var(--ai-text); font-size: 12.5px; cursor: pointer;
  transition: border-color .15s, color .15s, background .15s;
}
.sug:hover { border-color: var(--ai-accent); color: var(--ai-accent); background: var(--ai-accent-soft); }
.sug:disabled { opacity: .5; cursor: not-allowed; }

.ai-msg { display: flex; }
.ai-msg.user { justify-content: flex-end; }
.ai-body { min-width: 0; max-width: min(760px, 100%); display: flex; flex-direction: column; gap: 8px; }
.ai-msg.user .ai-body { align-items: flex-end; }

.bubble { font-size: 14px; line-height: 1.78; word-break: break-word; }
.user-bubble {
  padding: 9px 14px; background: #EDF1F7; color: #20242C;
  border: 1px solid #E2E7F0;
  border-radius: 12px 12px 4px 12px;
  white-space: pre-wrap;
}
.ai-bubble { color: var(--ai-text); padding: 2px 0; }
.ai-bubble[data-streaming="1"]::after {
  content: ""; display: inline-block; width: 7px; height: 14px; margin-left: 2px;
  vertical-align: -2px; background: var(--ai-accent);
  animation: caret 1s steps(2, start) infinite;
}
@keyframes caret { 50% { opacity: 0 } }
.ai-bubble :deep(h2), .ai-bubble :deep(h3), .ai-bubble :deep(h4) {
  margin: 14px 0 6px; font-size: 14px; font-weight: 600; line-height: 1.5;
}
.ai-bubble :deep(h2:first-child), .ai-bubble :deep(h3:first-child) { margin-top: 0; }
.ai-bubble :deep(p) { margin: 0 0 10px; }
.ai-bubble :deep(p:last-child) { margin-bottom: 0; }
.ai-bubble :deep(ul) { margin: 6px 0 10px; padding-left: 20px; }
.ai-bubble :deep(li) { margin: 3px 0; }
.ai-bubble :deep(code) {
  padding: 2px 6px; border-radius: 5px; background: #F2F3F5;
  font-family: ui-monospace, Menlo, monospace; font-size: 12.5px;
}
.ai-bubble :deep(pre) {
  margin: 10px 0; padding: 12px 14px; border: 1px solid var(--ai-border);
  border-radius: var(--ai-r-sm); background: #FAFBFC; overflow-x: auto;
}
.ai-bubble :deep(pre code) { padding: 0; background: none; }

/* 执行过程：阶段序列（折叠时只占一行） */
.ai-flow {
  width: fit-content; max-width: 100%;
  border: 1px solid var(--ai-border); border-radius: var(--ai-r-sm);
  background: #FAFBFC; overflow: hidden;
}
.flow-head {
  display: inline-flex; align-items: center; gap: 7px; width: 100%;
  padding: 5px 10px; border: 0; background: none; cursor: pointer;
  font-size: 11.5px; color: var(--ai-muted); text-align: left;
}
.flow-text { color: var(--ai-text); }
.flow-dot {
  width: 7px; height: 7px; border-radius: 50%; flex: none;
  background: var(--ai-muted);
}
.ai-flow.running .flow-dot { background: var(--ai-accent); animation: dot-pulse 1.1s ease-in-out infinite; }
.ai-flow.ok .flow-dot { background: var(--ai-ok); }
.ai-flow.failed .flow-dot { background: var(--ai-danger); }
.ai-flow.stopped .flow-dot { background: var(--ai-warn); }
@keyframes dot-pulse { 0%, 100% { opacity: .35; transform: scale(.85) } 50% { opacity: 1; transform: scale(1) } }
.flow-caret { margin-left: auto; transition: transform .15s; }
.flow-caret.open { transform: rotate(90deg); }
.flow-list {
  list-style: none; margin: 0; padding: 2px 10px 8px 10px;
  display: flex; flex-direction: column; gap: 4px;
  border-top: 1px dashed var(--ai-border);
}
.flow-list li {
  display: flex; align-items: center; gap: 7px;
  font-size: 11px; color: var(--ai-muted);
}
.flow-pip {
  width: 5px; height: 5px; border-radius: 50%; flex: none;
  background: var(--ai-border); box-shadow: 0 0 0 2px #fff;
}
.flow-list li.done .flow-pip { background: var(--ai-muted); }
.flow-list li.ok .flow-pip { background: var(--ai-ok); }
.flow-list li.running .flow-pip { background: var(--ai-accent); animation: dot-pulse 1.1s ease-in-out infinite; }
.flow-list li.waiting .flow-pip { background: var(--ai-warn); }
.flow-list li.failed .flow-pip { background: var(--ai-danger); }
.flow-list li.stopped .flow-pip { background: var(--ai-warn); }
.flow-list li.ok .flow-label,
.flow-list li.running .flow-label { color: var(--ai-text); }
.flow-note { color: var(--ai-muted); font-size: 10.5px; }

/* 工具状态卡：紧凑、可展开 */
.ai-trace { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: 6px; align-items: flex-start; }
.ai-trace li {
  width: fit-content; max-width: 100%;
  border: 1px solid var(--ai-border); border-radius: var(--ai-r-sm);
  background: #FAFBFC; color: var(--ai-muted); overflow: hidden;
}
.ai-trace li.failed { border-color: #F1C7C8; background: #FFF7F7; }
.ai-trace li.running { border-color: color-mix(in srgb, var(--ai-accent) 45%, var(--ai-border)); }
.ai-trace li.waiting { border-color: color-mix(in srgb, var(--ai-warn) 45%, var(--ai-border)); background: #FFFBF2; }
.trace-head {
  display: inline-flex; align-items: center; gap: 7px; width: 100%;
  padding: 5px 10px; border: 0; background: none; cursor: pointer;
  font-size: 11.5px; color: inherit; text-align: left;
}
.trace-spin {
  width: 10px; height: 10px; border-radius: 50%; flex: none;
  border: 1.5px solid var(--ai-border); border-top-color: var(--ai-accent);
}
.ai-trace li.running .trace-spin { animation: spin .8s linear infinite; }
.ai-trace li.ok .trace-spin { border-color: var(--ai-ok); background: var(--ai-ok); box-shadow: inset 0 0 0 2px #fff; }
.ai-trace li.failed .trace-spin { border-color: var(--ai-danger); background: var(--ai-danger); box-shadow: inset 0 0 0 2px #fff; }
@keyframes spin { to { transform: rotate(360deg) } }
.trace-name { color: var(--ai-text); font-weight: 500; font-family: ui-monospace, Menlo, monospace; }
.trace-state { color: var(--ai-muted); }
.ai-trace li.running .trace-state { color: var(--ai-accent); }
.ai-trace li.waiting .trace-state { color: var(--ai-warn); }
.ai-trace li.waiting .trace-spin { border-color: var(--ai-warn); box-shadow: inset 0 0 0 2px #fff; }
.ai-trace li.failed .trace-state { color: var(--ai-danger); }
.trace-caret { margin-left: auto; transition: transform .15s; color: var(--ai-muted); }
.trace-caret.open { transform: rotate(90deg); }
.trace-detail { padding: 2px 10px 8px 27px; font-size: 11px; line-height: 1.6; word-break: break-word; overflow-wrap: anywhere; max-height: 220px; overflow-y: auto; }
.trace-detail p { margin: 2px 0; }
.trace-detail em { font-style: normal; color: var(--ai-muted); margin-right: 6px; }
.trace-detail .dim { color: var(--ai-muted); }
.trace-cut { opacity: .8; }
.trace-brief {
  display: flex; gap: 6px; margin: 0; padding: 0 10px 6px 27px;
  font-size: 11px; color: var(--ai-muted); line-height: 1.5;
}
.brief-k { flex: none; opacity: .8; }
.brief-v {
  min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
  color: var(--ai-text); opacity: .78;
}

.ai-notice {
  padding: 7px 10px; border-left: 2px solid var(--ai-border);
  font-size: 12px; color: var(--ai-muted); white-space: pre-wrap;
}
.ai-error {
  padding: 10px 12px; border: 1px solid #F1C7C8; border-radius: var(--ai-r-sm);
  background: #FFF7F7; color: var(--ai-danger); font-size: 12.5px; line-height: 1.6;
  word-break: break-word;
}
.error-link { margin-left: 6px; color: inherit; }
.ai-meta { margin: 0; font-size: 11px; color: var(--ai-muted); }

/* 确认卡 */
.ai-action {
  margin-top: 4px; padding: 12px 14px; border: 1px solid var(--ai-border);
  border-radius: var(--ai-r-md); background: #fff; box-shadow: var(--ai-shadow);
}
.ai-action.pending { border-color: color-mix(in srgb, var(--ai-accent) 55%, var(--ai-border)); }
.ai-action.done { border-color: color-mix(in srgb, var(--ai-ok) 45%, var(--ai-border)); }
.ai-action.failed { border-color: #F1C7C8; }
.ai-action.expired, .ai-action.cancelled { opacity: .78; }
.action-head { margin: 0 0 6px; font-size: 12px; font-weight: 600; color: var(--ai-muted); }
.action-msg { margin: 0 0 8px; font-size: 13px; color: var(--ai-text); }
.action-ops-list { list-style: none; margin: 0 0 6px; padding: 0; display: flex; flex-direction: column; gap: 4px; }
.action-ops-list li { font-size: 12.5px; color: var(--ai-text); }
.action-ops-list b { font-weight: 600; }
.op-phase { margin-top: 6px; padding: 6px 10px; background: var(--ai-bg); border-radius: var(--ai-r-sm); }
.op-phase b { color: var(--ai-accent); }
.op-sub { display: block; font-size: 11px; color: var(--ai-muted); margin-top: 2px; }
.op-tag {
  margin-left: 6px; padding: 1px 7px; border: 1px solid var(--ai-border);
  border-radius: 999px; font-size: 10.5px; color: var(--ai-muted); background: var(--ai-bg);
}
.op-tag--normal { color: #6B7280; background: #F3F4F6; border-color: #E5E7EB; }
.op-tag--important { color: #2563EB; background: #EFF6FF; border-color: #BFDBFE; }
.op-tag--urgent { color: #DC2626; background: #FEF2F2; border-color: #FECACA; }
.action-count { margin: 0 0 8px; font-size: 11.5px; color: var(--ai-muted); }
.action-ops { display: flex; align-items: center; gap: 8px; margin-top: 4px; }
.action-ttl { font-size: 11px; color: var(--ai-muted); }
.action-state { margin: 6px 0 0; font-size: 12px; color: var(--ai-muted); word-break: break-word; }

/* ---------- 输入区 ---------- */
.composer-wrap { border-top: 1px solid var(--ai-border); background: #fff; padding: 12px 28px 10px; }
.composer {
  max-width: 820px; margin: 0 auto; display: flex; align-items: flex-end; gap: 10px;
  padding: 8px 8px 8px 14px; border: 1px solid var(--ai-border);
  border-radius: 12px; background: #fff; box-shadow: var(--ai-shadow);
  transition: border-color .15s, box-shadow .15s;
}
.composer:focus-within { border-color: var(--ai-accent); box-shadow: 0 0 0 3px var(--ai-accent-soft); }
.composer textarea {
  flex: 1; min-width: 0; max-height: 160px; resize: none; border: 0 !important;
  outline: none; box-shadow: none !important; background: transparent;
  padding: 7px 0; line-height: 1.6; font-size: 13.5px;
}
.send-btn {
  flex: none; min-width: 60px; height: 34px; border: 0; border-radius: 10px;
  background: var(--ai-accent); color: #fff; font-size: 13px; font-weight: 500; cursor: pointer;
}
.send-btn:hover { background: #3A69D2; }
.send-btn:disabled { opacity: .45; cursor: not-allowed; }
.send-btn.stop { background: #fff; color: var(--ai-text); border: 1px solid var(--ai-border); }
.send-btn.stop:hover { background: var(--ai-bg); }
.composer-hint { max-width: 820px; margin: 6px auto 0; text-align: right; font-size: 10.5px; color: var(--ai-muted); }
.page-note { padding: 0 20px 16px; font-size: 12px; color: var(--ai-muted); }

/* ---------- 响应式 ---------- */
@media (max-width: 1024px) {
  .ai-page-inner { padding: 12px 14px; gap: 12px; }
  .ai-page-inner { grid-template-columns: 220px minmax(0, 1fr); }
}
@media (max-width: 768px) {
  .ai-page { height: calc(100dvh - 97px); }
  .ai-page-inner, .ai-page-inner.is-collapsed { grid-template-columns: 1fr; padding: 10px; }
  .conv-panel {
    position: fixed; z-index: 60; left: 0; top: 0; bottom: 0; width: 280px;
    border-radius: 0; border: 0; border-right: 1px solid var(--ai-border);
    transform: translateX(-100%); transition: transform .2s ease;
  }
  .conv-panel.open { transform: translateX(0); }
  .drawer-mask {
    display: block; position: fixed; z-index: 55; inset: 0;
    background: rgba(16, 24, 40, .32);
  }
  .chat-bar { display: flex; }
  .drawer-btn { display: inline-flex; }
  .chat-thread { padding: 4px 14px 8px; }
  .composer-wrap { padding: 10px 12px 8px; }
  .chat-welcome { margin-top: 8vh; }
}
@media (max-width: 390px) {
  .ai-page-inner { padding: 6px; }
  .chat-thread { padding: 4px 10px 8px; }
  .sug { font-size: 12px; padding: 7px 10px; }
}

/* 动效克制：尊重系统减弱动效偏好 */
@media (prefers-reduced-motion: reduce) {
  .ai-bubble[data-streaming="1"]::after, .ai-trace li.running .trace-spin,
  .flow-dot, .flow-list li.running .flow-pip { animation: none; }
  .conv-panel { transition: none; }
}
</style>
