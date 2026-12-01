<script setup>
/**
 * AI 对话（AI 中心重设计 v2）
 * 功能不变：会话 CRUD、SSE 流式、工具轨迹、错误事件、两阶段确认。
 * 新增：工作状态机（thinking/tool_running/composing/streaming/completed/failed/interrupted）、
 * 欢迎态快捷建议、工具卡可展开、确认卡操作预览与过期倒计时、移动端历史抽屉。
 * 视觉：Minimal Modern SaaS —— 中性色、820px 内容限宽、无厚重卡片。
 */
import { computed, nextTick, onBeforeUnmount, onMounted, ref } from 'vue'
import { api, asList, errOf } from '../api/client'
import { confirmAsk } from '../composables/useConfirm'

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
  { label: '查看最近的专注记录', text: '我今天和最近几天完成了多少次番茄钟专注？' },
  { label: '搜索我的学习资料', text: '在我的笔记和文件里搜索学习资料相关内容' },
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
  create_project: '正在生成项目提案', create_todo: '正在生成待办提案',
  create_project_with_todos: '正在生成项目与待办提案', update_todo: '正在生成修改提案',
  create_note: '正在生成笔记提案', log_pomodoro: '正在生成专注记录提案',
}
const verbOf = t => TOOL_VERB[t] || `正在调用 ${t}`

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
    const anyPending = messages.value.some(m => (m.actions || []).some(a => a.status === 'pending'))
    if (!anyPending) { clearInterval(ticker); ticker = null }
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
  note.value = ''
  userScrolledUp = false
  input.value = ''
  autosize()
  messages.value.push({ role: 'user', content: text })
  const reply = { role: 'assistant', content: '', tools: [], actions: [], phase: 'thinking', startedAt: Date.now() }
  messages.value.push(reply)
  await scroll(true)
  try {
    controller = new AbortController()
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
            await scroll()
          } else if (evt.type === 'tool_result') {
            const item = reply.tools.find(t => t.id === evt.id)
            if (item) { item.ok = evt.ok; item.ms = evt.duration_ms || 0; item.preview = evt.preview || '' }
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
            await scroll()
          } else if (evt.type === 'error') {
            reply.error = evt.message || '模型服务不可用'
            reply.errorKind = evt.kind || 'upstream'
            reply.errorCfg = evt.kind === 'config'
            reply.phase = 'failed'
            abortPendingTools(reply)
            await scroll()
          } else if (evt.type === 'notice') {
            reply.notice = evt.text || ''
            await scroll()
          } else if (evt.delta) {
            reply.content += evt.delta
            reply.phase = 'streaming'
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
      abortPendingTools(reply)
    } else {
      reply.phase = 'completed'
      reply.ms = Date.now() - reply.startedAt
    }
  } catch (e) {
    if (e?.name === 'AbortError') { reply.phase = 'interrupted'; reply.notice = '已停止生成。' }
    else { reply.phase = 'failed'; reply.error = reply.error || `连接中断：${e?.message || '网络异常'}` }
    abortPendingTools(reply)
  } finally {
    controller = null
    sending.value = false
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
                <!-- 工具状态卡 -->
                <ul v-if="m.tools && m.tools.length" class="ai-trace">
                  <li v-for="t in m.tools" :key="t.id"
                      :class="t.ok === null ? 'running' : t.ok ? 'ok' : 'failed'">
                    <button type="button" class="trace-head" @click="t.open = !t.open">
                      <span class="trace-spin" aria-hidden="true"></span>
                      <span class="trace-name">{{ t.name }}</span>
                      <span class="trace-state">
                        {{ t.ok === null ? verbOf(t.name) : t.ok ? '完成' : (t.aborted ? '已中断' : '失败') }}
                        <template v-if="t.ok !== null && t.ms"> · {{ fmtMs(t.ms) }}</template>
                      </span>
                      <span class="trace-caret" :class="{ open: t.open }" aria-hidden="true">›</span>
                    </button>
                    <div v-if="t.open" class="trace-detail">
                      <p v-if="t.args && Object.keys(t.args).length"><em>参数</em>{{ JSON.stringify(t.args) }}</p>
                      <p v-if="t.preview"><em>结果</em>{{ t.preview }}</p>
                      <p v-if="!t.preview && t.ok === null" class="dim">执行中…</p>
                    </div>
                  </li>
                </ul>

                <!-- 状态一：正在思考 -->
                <div v-if="m.phase === 'thinking'" class="ai-status">
                  <span class="dots" aria-hidden="true"><i></i><i></i><i></i></span>
                  <span>正在思考</span>
                </div>
                <!-- 状态三：正在整理结果 -->
                <div v-else-if="m.phase === 'composing'" class="ai-status">
                  <span class="dots soft" aria-hidden="true"><i></i><i></i><i></i></span>
                  <span>已获取数据，正在整理结果……</span>
                </div>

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
  min-height: 0; display: flex; flex-direction: column;
  background: var(--ai-card); border: 1px solid var(--ai-border);
  border-radius: var(--ai-r-lg); overflow: hidden;
}
.chat-bar {
  display: none; align-items: center; gap: 10px;
  padding: 8px 12px; border-bottom: 1px solid var(--ai-border);
}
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

/* 工作状态：思考 / 整理 */
.ai-status {
  display: inline-flex; align-items: center; gap: 8px;
  font-size: 12.5px; color: var(--ai-muted);
}
.dots { display: inline-flex; gap: 4px; }
.dots i {
  width: 6px; height: 6px; border-radius: 50%; background: var(--ai-accent);
  animation: dot-bounce 1.2s ease-in-out infinite;
}
.dots i:nth-child(2) { animation-delay: .15s; }
.dots i:nth-child(3) { animation-delay: .3s; }
.dots.soft i { background: var(--ai-muted); animation-name: dot-fade; }
@keyframes dot-bounce {
  0%, 60%, 100% { transform: translateY(0); opacity: .45; }
  30% { transform: translateY(-4px); opacity: 1; }
}
@keyframes dot-fade { 0%, 100% { opacity: .3 } 50% { opacity: .9 } }

/* 工具状态卡：紧凑、可展开 */
.ai-trace { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: 6px; align-items: flex-start; }
.ai-trace li {
  width: fit-content; max-width: 100%;
  border: 1px solid var(--ai-border); border-radius: var(--ai-r-sm);
  background: #FAFBFC; color: var(--ai-muted); overflow: hidden;
}
.ai-trace li.failed { border-color: #F1C7C8; background: #FFF7F7; }
.ai-trace li.running { border-color: color-mix(in srgb, var(--ai-accent) 45%, var(--ai-border)); }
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
.ai-trace li.failed .trace-state { color: var(--ai-danger); }
.trace-caret { margin-left: auto; transition: transform .15s; color: var(--ai-muted); }
.trace-caret.open { transform: rotate(90deg); }
.trace-detail { padding: 2px 10px 8px 27px; font-size: 11px; line-height: 1.6; word-break: break-all; }
.trace-detail p { margin: 2px 0; }
.trace-detail em { font-style: normal; color: var(--ai-muted); margin-right: 6px; }
.trace-detail .dim { color: var(--ai-muted); }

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
  .dots i, .ai-bubble[data-streaming="1"]::after, .ai-trace li.running .trace-spin { animation: none; }
  .conv-panel { transition: none; }
}
</style>
