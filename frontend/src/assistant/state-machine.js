/**
 * 能量核心 · 状态机纯逻辑（无 Vue、无 DOM、无定时器）
 *
 * 单独抽出来的理由：状态优先级与"能不能自动回落"是最容易写错、又最难在
 * 真实 UI 里复现的部分。抽成纯函数之后，回归测试可以直接对着这张表断言
 * （`tests/test_p30_inbox_contract.py` 会读本文件校验），不需要跑浏览器。
 *
 * 8 态与真实事件一一对应，没有任何一态由定时器"制造"：
 *   idle          无请求、无气泡
 *   listening     用户按下发送（请求即将发出）
 *   thinking      请求已发出，等首个 token / 工具运行 / 等待确认
 *   responding   收到首个正文增量（原 speaking 更名）
 *   success       SSE 收到 [DONE]（1.6s 后回落 idle）
 *   error         传输或上游错误（2.4s 后回落 idle）
 *   greeting      问候气泡已渲染（无自动回落，由气泡关闭驱动）
 *   notification  通知气泡已渲染（无自动回落，由气泡关闭驱动）
 */

export const STATES = [
  'idle', 'listening', 'thinking', 'responding', 'success', 'error',
  'greeting', 'notification',
]

/** 高 → 低。数值越大越"该占屏"，低优先级不得覆盖高优先级。 */
export const PRIORITY = {
  error: 7,
  responding: 6,
  thinking: 5,
  listening: 4,
  notification: 3,
  greeting: 2,
  success: 1,
  idle: 0,
}

/**
 * 唯一允许"自己回落到 idle"的两个状态：它们是真实一轮结束后的收尾动画，
 * 不是伪造过程。greeting / notification **刻意不在表里** —— 它们由气泡
 * 的出现与关闭驱动，气泡还没看完就把球切回 idle 才是真的假。
 */
export const AUTO_RESET_MS = { success: 1600, error: 2400 }

export const isState = s => STATES.includes(s)

export const priorityOf = s => (isState(s) ? PRIORITY[s] : -1)

export const autoResetOf = s => AUTO_RESET_MS[s] || 0

export const hasAutoReset = s => autoResetOf(s) > 0

/**
 * 是否允许从 current 切到 next。
 * 同优先级允许（连续 delta 之间重复进入 responding 不该被拦）；
 * force 只给"会话开始/结束"这类必须抢占的位置用。
 */
export function shouldApply(current, next, force = false) {
  if (!isState(next)) return false
  if (force) return true
  return priorityOf(next) >= priorityOf(current)
}

/** 自动回落前要复核：期间若被更高优先级状态取代，就不许改写。 */
export function canResetToIdle(current, from) {
  return priorityOf(current) <= priorityOf(from)
}
