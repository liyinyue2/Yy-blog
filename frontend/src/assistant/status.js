/**
 * AI 助手状态总线（单例）
 *
 * 只做一件事：把「AI 真实请求生命周期」翻译成能量核心可消费的状态。
 * 唯一的数据来源是真实事件——
 *   - 发出请求 / 收到首个 token / 工具调用 / 流式增量 / 结束 / 失败
 *   - 主动气泡的展示与关闭
 * 不提供 setInterval 式的"假装在思考"，也没有任何默认轮播。
 *
 * 状态优先级与"谁能自动回落"这些易错规则放在 `state-machine.js`（纯函数，
 * 可被测试直接读源码校验），本文件只负责响应式容器与定时器。
 *
 * 使用方式：
 *   import { assistant } from '@/assistant/status'
 *   assistant.beginRequest()  // 一轮请求开始（会话独占：气泡只排队不抢状态）
 *   assistant.thinking()      // 请求已发出，等待响应
 *   assistant.pulse()         // 收到一段正文增量（内部映射到 responding）
 *   assistant.success()       // 本轮完成（1.6s 后自动回 idle）
 *   assistant.error()         // 失败（2.4s 后自动回 idle）
 *   assistant.endRequest()    // 一轮请求结束（此后才允许气泡升为 notification）
 */
import { reactive, readonly } from 'vue'
import {
  STATES, priorityOf, autoResetOf, shouldApply, canResetToIdle,
} from './state-machine'

export { STATES }

const state = reactive({
  status: 'idle',
  /** 最近一次增量到达的时间戳，Orb 用它做能量脉冲衰减 */
  pulseAt: 0,
  /** 本轮是否产生了任何输出，用于区分"空回复"与"正常结束" */
  hasOutput: false,
  /** 请求会话标记：true 期间到达的主动消息只入队，不调用 setState */
  requestSession: false,
})

let resetTimer = null

function clearReset() {
  if (resetTimer) {
    clearTimeout(resetTimer)
    resetTimer = null
  }
}

function set(next, { force = false, autoReset = 0 } = {}) {
  if (!shouldApply(state.status, next, force)) return false
  state.status = next
  clearReset()
  // greeting / notification 的 autoResetOf 是 0 —— 它们没有自动回落，必须如此
  const ms = autoReset > 0 ? autoReset : autoResetOf(next)
  if (ms > 0) {
    const from = next
    resetTimer = setTimeout(() => {
      // 回落前复核：这期间若已被更高优先级状态取代，就不许改写
      if (canResetToIdle(state.status, from)) {
        state.status = 'idle'
        state.hasOutput = false
      }
      resetTimer = null
    }, ms)
  }
  return true
}

export const assistant = {
  /** 只读给组件用，避免外部直接改 status 绕过语义 */
  view: readonly(state),

  /**
   * 回 idle：由真实动作驱动（气泡关闭、用户中断、显式复位），
   * 必须能压过任何"正在显示"的状态，所以 force。
   */
  idle() {
    clearReset()
    state.status = 'idle'
    state.hasOutput = false
  },

  /** 用户点了发送、请求已发出（会话开始：force 抢占） */
  listening() {
    set('listening', { force: true })
  },

  /** 等待模型响应 / 正在执行工具：没有任何增量时用它 */
  thinking() {
    set('thinking')
  },

  /** 收到正文增量：真实字节到了才切换，不是定时器 */
  pulse() {
    state.pulseAt = performance.now()
    state.hasOutput = true
    if (state.status !== 'responding') set('responding')
  },

  /** 兼容旧名（历史调用点写的是 speaking） */
  speaking() {
    assistant.pulse()
  },

  /**
   * 本轮成功结束。force：success 的优先级最低，若不抢占，
   * responding(6) 会把"完成"这一帧吃掉，球永远回不到 idle。
   * 这是"回合收尾"，属于规范里允许 force 的第二处。
   */
  success() {
    set('success', { force: true, autoReset: 1600 })
  },

  /** 本轮失败（网络 / 上游 / 配置错误）：同样是回合收尾，force */
  error() {
    set('error', { force: true, autoReset: 2400 })
  },

  /** 用户主动中断：回合收尾，force 回 idle */
  interrupted() {
    set('idle', { force: true })
  },

  /* ---------- 主动气泡（无自动回落，由气泡关闭驱动） ---------- */

  greeting() {
    if (state.requestSession) return false
    return set('greeting')
  },

  notification() {
    if (state.requestSession) return false
    return set('notification')
  },

  /* ---------- 请求会话独占 ---------- */

  beginRequest() {
    state.requestSession = true
  },

  endRequest() {
    state.requestSession = false
  },

  isRequestSession() {
    return state.requestSession
  },

  /** 调试/验收用：当前优先级数值 */
  priority() {
    return priorityOf(state.status)
  },
}
