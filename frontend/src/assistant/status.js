/**
 * AI 助手状态总线（单例）
 *
 * 只做一件事：把「AI 真实请求生命周期」翻译成能量核心可消费的状态。
 * 唯一的数据来源是真实事件——
 *   - 发出请求 / 收到首个 token / 工具调用 / 流式增量 / 结束 / 失败
 * 不提供 setInterval 式的"假装在思考"，也没有任何默认轮播。
 *
 * 使用方式：
 *   import { assistant } from '@/assistant/status'
 *   assistant.thinking()      // 请求已发出，等待响应
 *   assistant.pulse()         // 收到一段正文增量（驱动能量脉冲）
 *   assistant.success()       // 本轮完成（1.6s 后自动回 idle）
 *   assistant.error()         // 失败（2.4s 后自动回 idle）
 */
import { reactive, readonly } from 'vue'

export const STATES = ['idle', 'listening', 'thinking', 'speaking', 'success', 'error']

const state = reactive({
  status: 'idle',
  /** 最近一次增量到达的时间戳，Orb 用它做能量脉冲衰减 */
  pulseAt: 0,
  /** 本轮是否产生了任何输出，用于区分"空回复"与"正常结束" */
  hasOutput: false,
})

let resetTimer = null

function clearReset() {
  if (resetTimer) {
    clearTimeout(resetTimer)
    resetTimer = null
  }
}

function set(next, { autoReset = 0 } = {}) {
  if (!STATES.includes(next)) return
  state.status = next
  clearReset()
  if (autoReset > 0) {
    resetTimer = setTimeout(() => {
      state.status = 'idle'
      state.hasOutput = false
      resetTimer = null
    }, autoReset)
  }
}

export const assistant = {
  /** 只读给组件用，避免外部直接改 status 绕过语义 */
  view: readonly(state),

  idle() {
    clearReset()
    state.status = 'idle'
    state.hasOutput = false
  },

  /** 用户点了发送、请求已发出 */
  listening() {
    set('listening')
  },

  /** 等待模型响应 / 正在执行工具：没有任何增量时用它 */
  thinking() {
    set('thinking')
  },

  /** 收到正文增量：真实字节到了才切换，不是定时器 */
  pulse() {
    state.pulseAt = performance.now()
    state.hasOutput = true
    if (state.status !== 'speaking') set('speaking')
  },

  /** 本轮成功结束 */
  success() {
    set('success', { autoReset: 1600 })
  },

  /** 本轮失败（网络 / 上游 / 配置错误） */
  error() {
    set('error', { autoReset: 2400 })
  },

  /** 用户主动中断 */
  interrupted() {
    set('idle')
  },
}
