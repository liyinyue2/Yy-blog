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
import { QUICK_ACTIONS } from '../assistant/quickActions'
import { takePending, markInjected, pollOnce, flushAfterRequest } from '../assistant/events'
import KnowledgeLinks from './KnowledgeLinks.vue'
import WeeklyReportPanel from './WeeklyReportPanel.vue'
import GlassButton from '../components/vue-bits/GlassButton.vue'
import GlassIconButton from '../components/glass/GlassIconButton.vue'

const convs = ref([])
const current = ref(null)
const personas = ref([])
const personaId = ref(0)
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
  personaId.value = c.persona_id || 0
  drawer.value = false
  const r = await api(`/api/space/ai/conversations/${c.id}/messages`)
  messages.value = (r.ok ? asList(r.data) : []).map(m => ({
    ...m,
    // 主动消息单独一个 phase：它没有"执行过程"，也不参与重新生成
    origin: m.origin || '',
    phase: m.role === 'assistant'
      ? (m.origin === 'proactive' ? 'proactive' : 'completed')
      : undefined,
    flowOpen: false,
    flowTouched: false,
    endedAt: 0,
    tools: (m.tools || []).map(t => ({ ...t, preview: t.preview || '', open: false })),
    actions: (m.actions || []).map(a => hydrateAction(a)),
  }))
  await scroll(true)
  await drainProactive()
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

/* ---------- 角色绑定（S3 增量6）：会话级 persona，绑定即时生效于下一轮 ---------- */
const loadPersonas = async () => {
  const r = await api('/api/space/ai/personas')
  if (r.ok) personas.value = asList(r.data)
}
const assignPersona = async () => {
  if (!current.value) return
  const r = await api(`/api/space/ai/conversations/${current.value.id}/persona`, {
    method: 'PUT',
    body: JSON.stringify({ persona_id: personaId.value }),
  })
  if (!r.ok) { note.value = errOf(r.data, '绑定角色失败'); return }
  current.value.persona_id = personaId.value
  const p = personas.value.find(x => x.id === personaId.value)
  note.value = p ? `已切换角色：${p.name}` : '已切回默认助手'
}

/* ---------- 快捷操作（6 条，每条都走真实工具与真实 SSE） ---------- */
const SUGGESTIONS = QUICK_ACTIONS
const useSuggestion = a => runQuick(a)
const runQuick = a => {
  if (!a || sending.value) return
  // 「自由对话」不预设句子：它就是把光标放回输入框
  if (a.key === 'free' || !a.text) {
    taEl.value?.focus()
    return
  }
  input.value = a.text
  send()
}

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

/* 思考态文案：跟着真实阶段走，不是循环播放的假动画 */
const thinkLabel = m => m.phase === 'tool_running' ? '正在调用工具…'
  : m.phase === 'composing' ? '正在整理结果…'
    : '正在思考…'

const flowState = m => {  if (m.phase === 'failed') return 'failed'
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
/* 服务端重生成会截断该轮之后的全部消息；因此只有最后一条才给入口。
   用对象身份而不是 id：刚生成的那一条要等刷新后才有数据库 id。 */
const isLastMessage = m => m === messages.value[messages.value.length - 1]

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
const send = async (regenId = 0) => {
  const regen = Number(regenId) || 0
  const text = input.value.trim()
  if (sending.value) return
  if (!regen && !text) return
  if (!current.value) await create()
  if (!current.value) return
  sending.value = true
  // 请求会话开始：期间到达的主动通知只入队，不得抢走 thinking/responding
  assistant.beginRequest()
  assistant.listening()
  note.value = ''
  userScrolledUp = false
  if (regen) {
    // 重新生成：截断到目标消息（含）之前，原地换一条新的；**不新增用户消息**
    const at = messages.value.findIndex(x => x.id === regen)
    if (at >= 0) messages.value.splice(at)
  } else {
    input.value = ''
    autosize()
    messages.value.push({ role: 'user', content: text })
  }
  const reply = {
    role: 'assistant', content: '', tools: [], actions: [],
    phase: 'thinking', startedAt: Date.now(), endedAt: 0,
    flowOpen: true, flowTouched: false, origin: '', memories: [],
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
      body: JSON.stringify(regen
        ? { conversation_id: current.value.id, regenerate_message_id: regen }
        : { conversation_id: current.value.id, content: text }),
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
    // 请求会话结束：此刻才允许排队中的主动通知升为 notification
    assistant.endRequest()
    reply.endedAt = reply.endedAt || Date.now()
    // 本轮结束：用户没手动展开过就自动收起阶段序列，避免长会话里堆一屏过程
    if (!reply.flowTouched) reply.flowOpen = false
    await loadConvs()
    if (regen && current.value) {
      // 服务端在响应结束时才落库助手消息，等一拍再拉历史，否则会拉到旧快照
      await new Promise(r => setTimeout(r, 150))
      await open(current.value)
    }
    // 生成完成后仍应停在最新内容处；focus 用 preventScroll 避免浏览器跳滚
    userScrolledUp = false
    await scroll(true)
    taEl.value?.focus({ preventScroll: true })
    flushAfterRequest()
    if (!regen && text) {
      try {
        const picked = await extractMemories(text)
        if (picked.length) reply.memories = picked
      } catch { /* 记忆是锦上添花，失败静默 */ }
    }
  }
}
const stop = () => controller?.abort()

/** 点「重新生成」：把这条助手消息交给后端重做（不发新用户消息）。 */
/* ---------- 记忆候选（模型提、用户点确认才生效） ---------- */
const MEMORY_KIND = { nickname: '称呼', style: '交流风格', plan_pref: '做事偏好', note: '其他' }

const extractMemories = async text => {
  if (!text) return []
  // 服务端有"记忆意图关键词"闸门：没命中时一次模型调用都不会发，
  // 所以这里可以每次都问，不必在前端维护第二份关键词表。
  const r = await api('/api/assistant/memories/candidates', {
    method: 'POST', body: JSON.stringify({ text }),
  })
  if (!r.ok) return []
  return (r.data.items || []).map(x => ({ ...x }))
}

const decideMemory = async (item, action) => {
  const r = await api(`/api/assistant/memories/${item.id}/${action}`, { method: 'POST' })
  if (r.ok && r.data.memory) item.status = r.data.memory.status
}
const confirmMemory = it => decideMemory(it, 'confirm')
const rejectMemory = it => decideMemory(it, 'reject')

const regenerate = m => {
  if (!m || !m.id || sending.value) return
  if (m.origin === 'proactive') return          // 主动消息没有这个入口
  send(m.id)
}

/* ---------- AI 中心内：把待注入的主动消息写进当前对话 ---------- */
const drainProactive = async () => {
  if (!current.value) return
  const items = takePending()
  if (!items.length) return
  let done = 0
  for (const it of items) {
    const r = await api(`/api/space/ai/conversations/${current.value.id}/proactive`, {
      method: 'POST', body: JSON.stringify({ event_id: it.id }),
    })
    if (r.ok) done += 1
  }
  markInjected(done)
  if (done) await open(current.value)
}

onMounted(async () => {
  loadPersonas()
  await loadConvs()
  await drainProactive()
  // 进页面立刻补拉一次：用户刚做完事/刚进来，正是"该说话"的真实时机
  pollOnce().catch(() => {})
  await drainProactive()
})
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
            <GlassIconButton class="conv-collapse" title="收起历史" aria-label="收起历史"
                             :size="26" :radius="8" @click="collapsed = true; drawer = false">‹</GlassIconButton>
          </template>
          <GlassIconButton v-else class="conv-expand" title="展开历史" aria-label="展开历史"
                           :size="26" :radius="8" @click="collapsed = false">›</GlassIconButton>
        </div>

        <template v-if="!collapsed">
          <GlassButton class="new-conv" :height="34" @click="create">
            <span class="plus">＋</span> 新建对话
          </GlassButton>
          <div v-if="current && personas.length" class="conv-persona">
            <select class="conv-persona-sel" data-plain :value="personaId" @change="personaId = Number($event.target.value); assignPersona()">
              <option :value="0">默认助手</option>
              <option v-for="p in personas" :key="p.id" :value="p.id">{{ p.name }}</option>
            </select>
          </div>
          <div class="conv-list">
            <div v-for="g in groupedConvs" :key="g.label" class="conv-group">
              <p class="conv-group-label">{{ g.label }}</p>
              <div v-for="c in g.items" :key="c.id" class="conv-row">
                <button type="button" class="conv-item" data-plain
                        :class="{ on: current && current.id === c.id }" @click="open(c)">
                  <span class="conv-title">{{ c.title || '未命名' }}</span>
                  <span class="conv-time">{{ (c.updated_at || '').slice(5, 16).replace('T', ' ') }}</span>
                </button>
                <GlassIconButton class="conv-del" plain :size="20" :radius="6" title="删除对话"
                                 aria-label="删除对话" @click="remove(c)">×</GlassIconButton>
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
          <GlassButton class="drawer-btn" plain :width="56" :height="28" :radius="9"
                       @click="drawer = !drawer">历史</GlassButton>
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
                <!-- 执行过程：只有真正调用过工具才显示，普通文字回复不挂这个空壳 -->
                <div v-if="m.role === 'assistant' && m.origin !== 'proactive' && m.tools && m.tools.length"
                     class="ai-flow" :class="flowState(m)">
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

                <!-- 思考中：模型吐出第一个字符前，必须有一个可见的进行中状态，
                     否则等首 token 的那几秒里消息区是完全静止的。
                     已有工具卡时由卡片的转圈负责（避免一个动作出现三次提示），
                     但「整理结果」阶段没有工具卡在动，所以补在这里。 -->
                <div v-if="isLive(m) && !m.content && (!(m.tools && m.tools.length) || m.phase === 'composing')"
                     class="ai-think" role="status" aria-live="polite">
                  <span class="think-dots" aria-hidden="true"><i></i><i></i><i></i></span>
                  <span class="think-text">{{ thinkLabel(m) }}</span>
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

                <span v-if="m.origin === 'proactive'" class="origin-tag">主动</span>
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

                <!-- 记忆候选：与写操作确认卡视觉同族，但**不走**写入确认状态机 -->
                <div v-if="m.memories && m.memories.length" class="mem-card">
                  <p class="mem-head">要不要记住这些？确认后我才会用</p>
                  <ul class="mem-list">
                    <li v-for="it in m.memories" :key="it.id" :class="'is-' + it.status">
                      <span class="mem-kind">{{ MEMORY_KIND[it.kind] || it.kind }}</span>
                      <span class="mem-text">{{ it.content }}</span>
                      <span v-if="it.status === 'active'" class="mem-state">已记住</span>
                      <span v-else-if="it.status === 'rejected'" class="mem-state">已忽略</span>
                      <template v-else>
                        <GlassButton class="mem-ok" :width="52" :height="26" :radius="9"
                                     @click="confirmMemory(it)">记住</GlassButton>
                        <GlassButton class="mem-no" plain :width="52" :height="26" :radius="9"
                                     @click="rejectMemory(it)">忽略</GlassButton>
                      </template>
                    </li>
                  </ul>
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
                    <GlassButton class="act-ok" plain :width="80" :height="28" :radius="9"
                                 @click="confirmAction(a)">确认执行</GlassButton>
                    <GlassButton class="act-no" plain :width="56" :height="28" :radius="9"
                                 @click="cancelAction(a)">取消</GlassButton>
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

                <p v-if="m.phase === 'completed' && (m.ms || (m.role === 'assistant' && m.content))" class="ai-meta">
                  <template v-if="m.ms">本次回复耗时 {{ fmtMs(m.ms) }}<template v-if="m.tools && m.tools.length"> · {{ m.tools.length }} 次工具调用</template></template>
                  <button v-if="m.role === 'assistant' && m.origin !== 'proactive' && m.content && isLastMessage(m)"
                          type="button" class="regen-link" :disabled="sending" @click="regenerate(m)">重新生成</button>
                </p>
              </div>
            </div>
          </div>
        </div>

        <!-- 输入区固定在底部 -->
        <div class="composer-wrap">
          <div v-if="messages.length" class="qa-bar">
            <button v-for="a in QUICK_ACTIONS" :key="a.key" type="button" class="qa"
                    :disabled="sending" @click="runQuick(a)">{{ a.label }}</button>
          </div>
          <form class="composer" @submit.prevent="send">
            <textarea ref="taEl" v-model="input" rows="1" placeholder="输入消息，回车发送…"
                      :disabled="sending" @input="autosize" @keydown="e => {
                        if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); send() }
                      }"></textarea>
            <GlassButton v-if="sending" class="send-go" plain :width="64" :height="34" :radius="10"
                         title="停止生成" @click="stop">停止</GlassButton>
            <GlassButton v-else type="submit" class="send-go" :width="64" :height="34" :radius="10"
                         :disabled="!input.trim()">发送</GlassButton>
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
/* 不铺实色底：与网站管理/待办/云盘共用 body 背景与环境光斑，
   否则玻璃卡片背后是一块纯色，模糊出来的还是纯色，看起来像实心白板 */
.ai-page { height: calc(100vh - 97px); min-height: 520px; background: transparent; }
/* 桌面端改为吃掉内容区剩余高度（见 ai-center.css），不再写死外壳高度 */
@media (min-width: 761px) {
  .ai-page { height: auto; flex: 1 1 auto; min-height: 0; }
}
.ai-page-inner {
  width: 100%; margin: 0; padding: 16px 20px;
  display: grid; grid-template-columns: 240px minmax(0, 1fr); gap: 14px;
  height: 100%;
  transition: grid-template-columns .18s ease;
}
.ai-page-inner.is-collapsed { grid-template-columns: 56px minmax(0, 1fr); }

/* ---------- 历史栏 ---------- */
/* 两栏外壳与全站 .card 同一套玻璃：半透明底 + 背景模糊 + rim 高光 + 柔和外阴影。
   原先是不透明 --ai-card，在玻璃外壳里读起来像一块实心白板，深色下也不跟随主题。 */
/* 会话列表：透明，不做卡片底/描边/阴影——直接浮在页面上，与"简约"一致 */
.conv-panel {
  min-height: 0; display: flex; flex-direction: column;
  background: transparent; border: none;
  border-radius: var(--ai-r-lg); overflow: hidden;
}
.conv-head {
  height: 48px; padding: 0 14px; display: flex; align-items: center; justify-content: space-between;
  border-bottom: 1px solid var(--ai-border);
}
.conv-head h2 { margin: 0; font-size: 13.5px; font-weight: 600; color: var(--ai-text); }
/* vue-bits 迁移（2026-12-08）：收起/展开改 GlassIconButton，旧 icon-btn 配方作废；
   字形颜色走 --gl-ink（.gl-ib 自带 color），字形大小走包裹层 font-size（.gl-ib font: inherit） */
.conv-collapse, .conv-expand { --gl-ink: var(--ai-muted); font-size: 17px; line-height: 1; }
.conv-collapse:hover, .conv-expand:hover { --gl-ink: var(--ai-accent); }
.is-collapsed .conv-head { justify-content: center; padding: 0; }
/* 迁移后玻璃外观由 GlassButton 承担，这里只保留外边距 */
.new-conv { margin: 12px 12px 8px; }
.new-conv :deep(.gs-btn) { color: #dbe7ff; font-weight: 500; }
.plus { font-size: 14px; margin-right: 4px; }
.conv-list { flex: 1; overflow-y: auto; padding: 4px 8px 12px; }
.conv-group-label {
  margin: 12px 8px 6px; font-size: 10.5px; letter-spacing: .1em;
  color: var(--ai-muted); font-weight: 600;
}
.conv-row { position: relative; }
.conv-row + .conv-row { margin-top: 2px; }
.conv-item {
  width: 100%; display: flex; flex-direction: column; gap: 3px;
  /* glass.css 的全局 button 是 inline-flex + 居中，这里必须显式回到左对齐，
     否则短标题会被居中，长标题铺满——同一列表里两种对齐，看着像排版错乱 */
  align-items: stretch; justify-content: flex-start;
  padding: 8px 26px 8px 10px; border: 0; border-radius: var(--ai-r-sm); background: none;
  text-align: left; cursor: pointer; transition: background .14s;
  /* 抵消全局 button 的玻璃 rim：列表项是"文字条目"，不该每个都套一圈描边 */
  box-shadow: none;
  -webkit-backdrop-filter: none; backdrop-filter: none;
}
.conv-item:hover { background: var(--gbtn-bg-soft); }
.conv-item.on { background: var(--ai-accent-soft); }
.conv-item.on .conv-title { color: var(--ai-accent); font-weight: 600; }
.conv-title {
  font-size: 13px; line-height: 1.4; color: var(--ai-text); overflow: hidden;
  text-overflow: ellipsis; white-space: nowrap; max-width: 100%;
}
.conv-time { font-size: 10.5px; color: var(--ai-muted); font-variant-numeric: tabular-nums; }
/* vue-bits 迁移（2026-12-08）：conv-del 改 GlassIconButton plain 20×20；
   包裹层只留定位与悬停显隐，玻璃外观与字形颜色由组件承担（--gl-ink） */
.conv-del {
  position: absolute; right: 6px; top: 50%; transform: translateY(-50%);
  --gl-ink: var(--ai-muted); font-size: 14px; line-height: 1; opacity: 0;
}
.conv-row:hover .conv-del { opacity: 1; }
.conv-del:hover { --gl-ink: var(--ai-danger); }
.conv-empty { padding: 8px 10px; font-size: 12px; color: var(--ai-muted); }
.conv-persona { padding: 0 8px 8px; }
.conv-persona-sel {
  width: 100%;
  padding: 6px 8px;
  border: 1px solid rgba(255, 255, 255, .14);
  border-radius: 9px;
  background: rgba(15, 21, 34, .42);
  color: #e8eefc;
  font-size: 12.5px;
  outline: none;
  cursor: pointer;
}
.conv-persona-sel:hover { border-color: rgba(255, 255, 255, .26); }
.conv-persona-sel option { background: #10141c; color: #e8eefc; }
.drawer-mask { display: none; }

/* ---------- 对话主体 ---------- */
.chat-panel {
  position: relative;
  min-height: 0; display: flex; flex-direction: column;
  background: transparent; border: none;
  border-radius: var(--ai-r-lg); overflow: hidden;
}
.chat-bar {
  display: flex; align-items: center; gap: 10px;
  /* 与左侧 .conv-head 同高，两栏的页头基线才对得上 */
  min-height: 48px; padding: 0 14px; border-bottom: 1px solid var(--ai-border);
}
.drawer-btn { display: none; }
.chat-bar-ops { margin-left: auto; display: flex; gap: 6px; }
.bar-btn {
  display: inline-flex; align-items: center; height: 28px;
  padding: 0 12px; border: none; border-radius: var(--ai-r-sm);
  background: var(--gbtn-bg); color: var(--ai-muted); font-size: 12px; cursor: pointer;
  box-shadow: var(--gbtn-rim);
  -webkit-backdrop-filter: var(--gbtn-blur); backdrop-filter: var(--gbtn-blur);
  transition: color .15s, background .15s;
}
.bar-btn:hover { background: var(--gbtn-bg-hover); color: var(--ai-text); }
.bar-btn.on { background: var(--gbtn-tint-accent); color: var(--ai-accent); }
.chat-title {
  font-size: 13.5px; font-weight: 600; color: var(--ai-text);
  overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
}
.chat-scroll { flex: 1; min-height: 0; overflow-y: auto; padding: 26px 0 16px; }
.chat-thread {
  max-width: 820px; margin: 0 auto; padding: 4px 28px 8px;
  display: flex; flex-direction: column; gap: 20px;
}

/* 欢迎态 */
.chat-welcome { margin: clamp(24px, 8vh, 96px) auto 0; max-width: 560px; text-align: center; padding: 0 8px; }
.chat-welcome h3 { margin: 0 0 8px; font-size: 19px; font-weight: 600; color: var(--ai-text); }
.chat-welcome p { margin: 0 0 20px; font-size: 13px; color: var(--ai-muted); }
.sug-list { display: flex; flex-wrap: wrap; gap: 8px; justify-content: center; }
.sug {
  padding: 8px 14px; border: none; border-radius: 999px;
  background: var(--gbtn-bg); color: var(--ai-text); font-size: 12.5px; cursor: pointer;
  box-shadow: var(--gbtn-rim), var(--gbtn-shadow);
  -webkit-backdrop-filter: var(--gbtn-blur); backdrop-filter: var(--gbtn-blur);
  transition: color .15s, background .15s;
}
.sug:hover { background: var(--gbtn-bg-hover); color: var(--ai-accent); }
.sug:disabled { opacity: .5; cursor: not-allowed; }

.ai-msg { display: flex; }
.ai-msg.user { justify-content: flex-end; }
.ai-body { min-width: 0; max-width: min(760px, 100%); display: flex; flex-direction: column; gap: 8px; }
/* 用户气泡不占满整行：长文本时保持右侧对齐的"对话感"，
   与助手侧通栏正文形成明确区分，而不是两边都撑到同宽 */
.ai-msg.user .ai-body { align-items: flex-end; max-width: min(78%, 640px); }

.bubble { font-size: 14px; line-height: 1.78; word-break: break-word; }
/* 用户气泡：玻璃底 + hairline 边，与助手侧靠"位置"区分，
   不再给它单独的灰蓝实色 —— 同一套材质才像同一个产品（深色下也能自动跟随）。 */
.user-bubble {
  padding: 9px 14px; background: var(--gbtn-bg); color: var(--ai-text);
  border: 1px solid var(--hairline);
  box-shadow: var(--gbtn-shadow);
  -webkit-backdrop-filter: var(--gbtn-blur); backdrop-filter: var(--gbtn-blur);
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
  padding: 2px 6px; border-radius: 5px;
  /* 用 ink 的透明叠加代替固定灰：浅色下压暗、深色下提亮，一套值两套主题都成立 */
  background: color-mix(in srgb, var(--ink) 7%, transparent);
  font-family: ui-monospace, Menlo, monospace; font-size: 12.5px;
}
.ai-bubble :deep(pre) {
  margin: 10px 0; padding: 12px 14px; border: 1px solid var(--hairline);
  border-radius: var(--ai-r-sm); background: color-mix(in srgb, var(--ink) 4%, transparent); overflow-x: auto;
}
.ai-bubble :deep(pre code) { padding: 0; background: none; }

/* 执行过程：阶段序列（折叠时只占一行）；去边框，只留极淡底 */
.ai-flow {
  width: fit-content; max-width: 100%;
  border: none; border-radius: var(--ai-r-sm);
  background: color-mix(in srgb, var(--ink) 3%, transparent); overflow: hidden;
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
/* 思考中：三点依次起伏 + 文案轻微呼吸。仅用透明度与位移，
   不加发光/渐变/旋转环——那类效果最像"装饰性 AI 感"，与全站克制动效不一致 */
.ai-think {
  display: inline-flex; align-items: center; gap: 9px;
  padding: 3px 2px 3px 0;
  color: var(--ai-muted); font-size: 12.5px;
}
.think-dots { display: inline-flex; align-items: center; gap: 4px; height: 14px; }
.think-dots i {
  width: 5px; height: 5px; border-radius: 50%;
  background: var(--ai-accent); opacity: .45;
  animation: think-bounce 1.15s ease-in-out infinite;
}
.think-dots i:nth-child(2) { animation-delay: .16s; }
.think-dots i:nth-child(3) { animation-delay: .32s; }
.think-text { animation: think-breathe 1.8s ease-in-out infinite; }
@keyframes think-bounce {
  0%, 60%, 100% { transform: translateY(0); opacity: .4; }
  30% { transform: translateY(-4px); opacity: 1; }
}
@keyframes think-breathe { 0%, 100% { opacity: .62 } 50% { opacity: 1 } }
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
  background: var(--ai-border); box-shadow: 0 0 0 2px var(--ai-card);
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
  border: 1px solid var(--hairline); border-radius: var(--ai-r-sm);
  background: color-mix(in srgb, var(--ink) 4%, transparent); color: var(--ai-muted); overflow: hidden;
}
.ai-trace li.failed {
  border-color: color-mix(in srgb, var(--danger) 35%, var(--hairline));
  background: color-mix(in srgb, var(--danger) 10%, transparent);
}
.ai-trace li.running { border-color: color-mix(in srgb, var(--ai-accent) 45%, var(--hairline)); }
.ai-trace li.waiting {
  border-color: color-mix(in srgb, var(--ai-warn) 45%, var(--hairline));
  background: color-mix(in srgb, var(--ai-warn) 10%, transparent);
}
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
.ai-trace li.ok .trace-spin { border-color: var(--ai-ok); background: var(--ai-ok); box-shadow: inset 0 0 0 2px var(--ai-card); }
.ai-trace li.failed .trace-spin { border-color: var(--ai-danger); background: var(--ai-danger); box-shadow: inset 0 0 0 2px var(--ai-card); }
@keyframes spin { to { transform: rotate(360deg) } }
.trace-name { color: var(--ai-text); font-weight: 500; font-family: ui-monospace, Menlo, monospace; }
.trace-state { color: var(--ai-muted); }
.ai-trace li.running .trace-state { color: var(--ai-accent); }
.ai-trace li.waiting .trace-state { color: var(--ai-warn); }
.ai-trace li.waiting .trace-spin { border-color: var(--ai-warn); box-shadow: inset 0 0 0 2px var(--ai-card); }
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
  padding: 10px 12px; border-radius: var(--ai-r-sm);
  border: 1px solid color-mix(in srgb, var(--danger) 35%, var(--hairline));
  background: color-mix(in srgb, var(--danger) 10%, transparent);
  color: var(--ai-danger); font-size: 12.5px; line-height: 1.6;
  word-break: break-word;
}
.error-link { margin-left: 6px; color: inherit; }
.ai-meta { margin: 0; font-size: 11px; color: var(--ai-muted); }

/* 确认卡 */
.ai-action {
  margin-top: 4px; padding: 12px 14px; border: 1px solid var(--hairline);
  border-radius: var(--ai-r-md); background: var(--gbtn-bg);
  box-shadow: var(--gbtn-rim), var(--gbtn-shadow);
  -webkit-backdrop-filter: var(--gbtn-blur); backdrop-filter: var(--gbtn-blur);
}
.ai-action.pending { border-color: color-mix(in srgb, var(--ai-accent) 55%, var(--hairline)); }
.ai-action.done { border-color: color-mix(in srgb, var(--ai-ok) 45%, var(--hairline)); }
.ai-action.failed { border-color: color-mix(in srgb, var(--danger) 35%, var(--hairline)); }
.ai-action.expired, .ai-action.cancelled { opacity: .78; }
.action-head { margin: 0 0 6px; font-size: 12px; font-weight: 600; color: var(--ai-muted); }
.action-msg { margin: 0 0 8px; font-size: 13px; color: var(--ai-text); }
.action-ops-list { list-style: none; margin: 0 0 6px; padding: 0; display: flex; flex-direction: column; gap: 4px; }
.action-ops-list li { font-size: 12.5px; color: var(--ai-text); }
.action-ops-list b { font-weight: 600; }
.op-phase { margin-top: 6px; padding: 6px 10px; background: color-mix(in srgb, var(--ink) 4%, transparent); border-radius: var(--ai-r-sm); }
.op-phase b { color: var(--ai-accent); }
.op-sub { display: block; font-size: 11px; color: var(--ai-muted); margin-top: 2px; }
.op-tag {
  margin-left: 6px; padding: 1px 7px; border: 1px solid var(--ai-border);
  border-radius: 999px; font-size: 10.5px; color: var(--ai-muted);
  background: color-mix(in srgb, var(--ink) 5%, transparent);
}
/* 三级优先级与全站 glass.css 的 .g-tag.p-* 用同一套 token：
   普通=中性灰(ink-3) / 重要=蓝(accent) / 紧急=红(danger)。
   底色直接复用 --gbtn-tint-accent / --gbtn-tint-danger（浅色 12%/10%、深色 22%/18%，
   即全站已调好的两套透明度），边框按 40% 与 hairline 混合，深浅主题都不用手写值。 */
.op-tag--normal {
  color: var(--ink-3);
  background: var(--gbtn-bg);
  border-color: var(--hairline);
}
.op-tag--important {
  color: var(--accent);
  background: var(--gbtn-tint-accent);
  border-color: color-mix(in srgb, var(--accent) 40%, var(--hairline));
}
.op-tag--urgent {
  color: var(--danger);
  background: var(--gbtn-tint-danger);
  border-color: color-mix(in srgb, var(--danger) 40%, var(--hairline));
}
.action-count { margin: 0 0 8px; font-size: 11.5px; color: var(--ai-muted); }
.action-ops { display: flex; align-items: center; gap: 8px; margin-top: 4px; }
.action-ttl { font-size: 11px; color: var(--ai-muted); }
.action-state { margin: 6px 0 0; font-size: 12px; color: var(--ai-muted); word-break: break-word; }

/* 主动消息标记：一个标签就够，不重做气泡样式 */
.origin-tag {
  align-self: flex-start;
  padding: 1px 8px; border-radius: 999px; font-size: 10.5px;
  color: var(--accent); background: var(--gbtn-tint-accent);
  border: 1px solid color-mix(in srgb, var(--accent) 35%, var(--hairline));
}

/* 重新生成：并进"耗时"一行，做成低调的内联链接，不单独占一行按钮 */
.regen-link {
  margin-left: 8px; padding: 0; border: none;
  background: none; color: var(--ai-muted); font-size: 11px; cursor: pointer;
}
.regen-link:hover { color: var(--accent); text-decoration: underline; }
.regen-link:disabled { opacity: .5; cursor: not-allowed; }

/* 记忆候选卡：与写操作确认卡同一视觉语言（.ai-action 的玻璃+边框），
   但它是"要不要记住"的偏好确认，不是写入确认，所以**不复用**那套状态机 */
.mem-card {
  margin-top: 4px; padding: 10px 12px;
  border: 1px solid var(--hairline); border-radius: var(--ai-r-md);
  background: var(--gbtn-bg); box-shadow: var(--gbtn-rim);
}
.mem-head { margin: 0 0 8px; font-size: 11.5px; color: var(--ai-muted); }
.mem-list { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: 6px; }
.mem-list li { display: flex; align-items: center; gap: 7px; flex-wrap: wrap; font-size: 12.5px; }
.mem-kind {
  flex: none; padding: 1px 7px; border-radius: 999px; font-size: 10px;
  color: var(--ai-accent); background: var(--gbtn-tint-accent);
  border: 1px solid color-mix(in srgb, var(--accent) 35%, var(--hairline));
}
.mem-text { flex: 1; min-width: 0; color: var(--ai-text); word-break: break-word; }
.mem-state { flex: none; font-size: 10.5px; color: var(--ai-muted); }
.mem-list li.is-active .mem-text { color: var(--ai-text); }
.mem-list li.is-rejected { opacity: .6; }

/* ---------- 输入区 ---------- */
/* 快捷操作条：贴在输入框上方；放不下自动换行，不横向滚动（窄面板里横向滚会显得"被裁切"） */
.qa-bar {
  max-width: 820px; margin: 0 auto 8px;
  display: flex; flex-wrap: wrap; gap: 6px;
}
.qa {
  flex: none; padding: 4px 11px; border: none; border-radius: 999px;
  background: var(--gbtn-bg); color: var(--ai-muted); font-size: 11.5px; cursor: pointer;
  box-shadow: none;
  -webkit-backdrop-filter: none; backdrop-filter: none;
  transition: background .15s, color .15s;
}
.qa:hover { background: var(--gbtn-bg-hover); color: var(--ai-text); }
.qa:disabled { opacity: .5; cursor: not-allowed; }
/* 输入区内嵌在玻璃面板里，只留一条 hairline 分隔，不再单独铺白底 */
.composer-wrap { border-top: 1px solid var(--hairline); background: transparent; padding: 12px 28px 10px; }
/* 浮起玻璃：比周围卡片更"实"一档，看起来像可输入；聚焦时仍用 accent 边 + 3px 焦点环 */
.composer {
  max-width: 820px; margin: 0 auto; display: flex; align-items: flex-end; gap: 10px;
  padding: 8px 8px 8px 14px; border: 1px solid var(--hairline);
  border-radius: 12px; background: var(--gbtn-bg-on); box-shadow: var(--gbtn-shadow);
  -webkit-backdrop-filter: var(--gbtn-blur); backdrop-filter: var(--gbtn-blur);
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
  background: var(--ai-accent); color: var(--accent-ink); font-size: 13px; font-weight: 500; cursor: pointer;
}
/* vue-bits GlassSurface 迁移（2026-12-08）：发送/停止改 GlassButton。
   类名从 send-btn 改为 send-go：bubble-skin.css:78 的全局 .send-btn:not(.stop)
   会把 accent 底色刷到包裹层；scoped 只补墨色与禁用态 */
.send-go { flex: none; }
.send-go :deep(.gs-btn) { color: #dbe7ff; font-weight: 500; }
.send-go :deep(.gs-btn:disabled) { opacity: .45; cursor: not-allowed; }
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
    border-radius: 0; border: 0; border-right: 1px solid var(--hairline);
    /* 贴边的全屏抽屉不留外描边，只保留一层外阴影 */
    background: var(--glass-bg-strong);
    box-shadow: var(--gbtn-shadow);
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
  .flow-dot, .flow-list li.running .flow-pip,
  .think-dots i, .think-text { animation: none; }
  .think-dots i { opacity: .8; }
  .conv-panel { transition: none; }
}
</style>
