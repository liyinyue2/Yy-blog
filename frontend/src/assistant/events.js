/**
 * 主动消息通道（轮询单例）
 *
 * 选轮询而不是 SSE 的理由写在架构文档第六章：所有状态都在 SQLite，
 * 轮询天然幂等、天然多 worker 安全、天然不怕重启；陪伴消息的价值在
 * "内容对"，不在"早 3 秒"。本模块**只拉取与消费**，不产生任何事件。
 *
 * 三条硬约束：
 * 1. 45s 基础间隔；`document.hidden` 时**暂停**（不排下一次），
 *    `visibilitychange` 恢复时立即补拉一次；
 * 2. 失败退避：连续失败间隔翻倍，上限 5 分钟；不弹任何错误打扰用户；
 * 3. `assistant.isRequestSession()` 为真（正在聊天）时，事件**只入队**，
 *    不调用状态机 —— 这是"通知把思考态覆盖掉"的唯一解法。
 */
import { reactive } from 'vue'
import { api, isAuthed } from '../api/client'
import { assistant } from './status'

export const POLL_MS = 45000
export const MAX_BACKOFF_MS = 300000
export const MAX_QUEUE = 3

const store = reactive({
  /** 正在显示的那一条（同时最多 1 条） */
  current: null,
  /** 等待显示的事件（上限 3，超出丢最旧） */
  queue: [],
  /** AI 中心路由下收到的事件：不弹气泡，留给对话页注入 */
  pendingInject: [],
  /** 轮询游标：只拉 id 更大的事件 */
  after: 0,
  failures: 0,
  running: false,
  /** 用户在设置里关掉气泡后，事件只 ack 不展示 */
  showBubble: true,
  /** 当前是否在 AI 中心（Dock 路由切换时写入） */
  inAiCenter: false,
  stats: { polls: 0, events: 0, acks: 0, injected: 0, failures: 0 },
})

let timer = null
let visibilityBound = false
/** 同一时刻只允许一个在途请求：并发路由上报 + 定时轮询可能同时触发 */
let inFlight = false
const consumed = new Set()

export const bus = store
export const stats = () => ({ ...store.stats })

function isHidden() {
  return typeof document !== 'undefined' && document.hidden === true
}

function clearTimer() {
  if (timer) {
    clearTimeout(timer)
    timer = null
  }
}

function schedule(ms) {
  clearTimer()
  if (!store.running) return
  timer = setTimeout(() => { tick() }, ms)
}

/** 失败退避：0 次失败 = 基础间隔；每多一次翻倍，上限 5 分钟。 */
export function nextDelay() {
  if (!store.failures) return POLL_MS
  return Math.min(POLL_MS * 2 ** store.failures, MAX_BACKOFF_MS)
}

async function ack(id) {
  if (!id) return
  store.stats.acks += 1
  await api(`/api/assistant/inbox/${id}/ack`, { method: 'POST' }).catch(() => null)
}

function enqueue(item) {
  if (!item || !item.id || consumed.has(item.id)) return
  consumed.add(item.id)
  store.stats.events += 1
  if (store.inAiCenter) {
    store.pendingInject.push(item)
    return
  }
  store.queue.push(item)
  while (store.queue.length > MAX_QUEUE) store.queue.shift()
}

/** 展示队列里的下一条（受"请求会话独占"与 show_bubble 双重约束）。 */
export function flush() {
  if (store.inAiCenter) return
  if (!store.queue.length) return
  if (assistant.isRequestSession()) return
  if (!store.showBubble) {
    // 只 ack 不弹：用户明确不想被打扰，但事件也不该反复投递
    while (store.queue.length) ack(store.queue.shift().id)
    return
  }
  if (store.current) return
  const next = store.queue.shift()
  store.current = next
  if (next.kind === 'greeting') assistant.greeting()
  else assistant.notification()
  ack(next.id)
}

/** 一轮请求结束后由 SpaceAiChat 调用：把排队中的通知升为 notification。 */
export function flushAfterRequest() {
  flush()
}

export function closeBubble() {
  store.current = null
  assistant.idle()
  flush()
}

export async function dismissBubble() {
  const cur = store.current
  store.current = null
  assistant.idle()
  if (cur && cur.id) {
    await api(`/api/assistant/inbox/${cur.id}/dismiss`, { method: 'POST' }).catch(() => null)
  }
  flush()
}

/** 拉一次（也用于"刚做完事"的立即补拉）。 */
export async function pollOnce() {
  if (!store.running || !isAuthed()) return { ok: false, skipped: 'inactive' }
  if (inFlight) return { ok: false, skipped: 'in_flight' }   // 去重，避免密集打到后端
  inFlight = true
  store.stats.polls += 1
  try {
    const r = await api(`/api/assistant/inbox?after=${store.after}`)
    if (!r.ok) {
      store.failures += 1
      store.stats.failures += 1
      return r
    }
    store.failures = 0
    const items = (r.data && r.data.items) || []
    for (const it of items) {
      if (it && it.id > store.after) store.after = it.id
      enqueue(it)
    }
    flush()
    return r
  } finally {
    inFlight = false
  }
}

async function tick() {
  timer = null
  if (!store.running) return
  if (isHidden()) return          // 隐藏：暂停（不排下一次），等 visibilitychange
  await pollOnce()
  if (store.running && !isHidden()) schedule(nextDelay())
}

function onVisibility() {
  if (!store.running) return
  if (isHidden()) {
    clearTimer()                  // 切走就停，别在后台白刷
    return
  }
  schedule(0)                     // 切回立刻补拉一次
}

async function loadSettings() {
  const r = await api('/api/assistant/settings')
  if (r.ok && r.data && r.data.settings) applySettings(r.data.settings)
}

function bindVisibility() {
  if (!visibilityBound && typeof document !== 'undefined') {
    document.addEventListener('visibilitychange', onVisibility)
    visibilityBound = true
  }
}

export async function start() {
  if (store.running || !isAuthed()) return
  bindVisibility()
  store.running = true
  // 先读设置：总开关关闭时 applySettings() 会把 running 关掉，这里就不再排轮询
  await loadSettings()
  if (store.running) schedule(0)
}

export function stop() {
  store.running = false
  clearTimer()
  if (visibilityBound && typeof document !== 'undefined') {
    document.removeEventListener('visibilitychange', onVisibility)
    visibilityBound = false
  }
  store.queue.length = 0
  store.pendingInject.length = 0
  store.current = null
  consumed.clear()
}

export function setInAiCenter(value) {
  store.inAiCenter = !!value
  if (!store.inAiCenter) return
  // 切进 AI 中心：还没展示的直接转到待注入队列，不丢失
  while (store.queue.length) store.pendingInject.push(store.queue.shift())
  if (store.current) {
    store.pendingInject.push(store.current)
    store.current = null
    assistant.idle()
  }
}

/** 对话页取走待注入事件（取走即清空，避免重复注入）。 */
export function takePending() {
  const out = store.pendingInject.slice()
  store.pendingInject.length = 0
  return out
}

export function markInjected(n = 1) {
  store.stats.injected += n
}

export function isPolling() {
  return store.running && timer !== null
}

/* ---------- 设置联动 ---------- */

/** 事件种类 → 对应的设置开关（气泡上「这类不再提醒」用同一张表）。 */
export const KIND_SWITCH = {
  task_done: 'completion_feedback',
  focus_done: 'completion_feedback',
  project_risk: 'project_risk_reminders',
  project_insight: 'project_risk_reminders',
}

export const SWITCH_LABEL = {
  completion_feedback: '完成反馈',
  project_risk_reminders: '项目风险提醒',
  task_reminders: '任务提醒',
  greeting_enabled: '主动问候',
}

export function settingKeyOf(kind) {
  return KIND_SWITCH[kind] || 'task_reminders'
}

/**
 * 「这类不再提醒」：把对应开关置 0（其余设置不动），并关掉当前气泡。
 * 返回提示文案，由气泡短暂显示后自行关闭。
 */
export async function muteKind(kind) {
  const key = settingKeyOf(kind)
  const r = await api('/api/assistant/settings', {
    method: 'PUT', body: JSON.stringify({ [key]: 0 }),
  })
  const label = SWITCH_LABEL[key] || '这类提醒'
  if (!r.ok) return { ok: false, key, message: '关闭失败，请到设置里手动关闭' }
  store.current = null
  assistant.idle()
  flush()
  return { ok: true, key, message: `已关闭「${label}」，可在设置中恢复` }
}

/**
 * 应用设置：**关掉总开关就真的停**。
 *
 * 后端 `emit()` 已经按总开关拦下（不入库），前端这边还要做两件事：
 * ① 停掉轮询定时器（不该继续问"有没有新消息"）；
 * ② 把已入队但还没展示的事件 ack 掉 —— 用户明确说了不要打扰，
 *    留着队列下次开开关时突然全弹出来，比不关还糟。
 */
export function applySettings(settings) {
  if (!settings || typeof settings !== 'object') return
  store.showBubble = settings.show_bubble !== 0
  const enabled = settings.proactive_enabled !== 0
  if (!enabled) {
    clearTimer()
    while (store.queue.length) ack(store.queue.shift().id)
    store.pendingInject.length = 0
    if (store.current) {
      store.current = null
      assistant.idle()
    }
    store.running = false
    if (visibilityBound && typeof document !== 'undefined') {
      document.removeEventListener('visibilitychange', onVisibility)
      visibilityBound = false
    }
  } else if (!store.running && isAuthed()) {
    // 用户在同一个会话里把总开关又打开：必须立刻恢复轮询。
    // 否则设置页保存成功后按钮亮了，但要刷新页面才重新拉消息。
    bindVisibility()
    store.running = true
    schedule(0)
  }
}

/** 仅供测试/调试：把内部状态清干净。 */
export function __resetForTest() {
  stop()
  store.after = 0
  store.failures = 0
  store.showBubble = true
  store.inAiCenter = false
  store.stats.polls = 0
  store.stats.events = 0
  store.stats.acks = 0
  store.stats.injected = 0
  store.stats.failures = 0
}
