/**
 * 登录会话标识（问候去重键的窗口）
 *
 * 用户选定的粒度是「每次登录一次」，不是「每天一次」：
 * 登录成功时生成一个 UUID 写进 localStorage，登出时删掉。
 * 后端用它拼 `{user_id}:greeting:login:{session_id}` 做去重 ——
 * 缺失它时后端**不会**生成问候（宁可不问候，也不要每次刷新都打招呼）。
 *
 * 为什么存 localStorage 而不是 sessionStorage：
 * 同一标签页刷新不该重新问候；关掉浏览器再打开（=重新登录）才该再来一次。
 * 令牌存 sessionStorage 是因为它要跟标签页同生共死，两者语义不同。
 */
export const SESSION_KEY = 'assistant-session-id'

function safeStore(store) {
  if (store) return store
  try {
    return typeof localStorage !== 'undefined' ? localStorage : null
  } catch {
    return null            // 隐私模式/被禁用时降级为"本次不问候"
  }
}

/** 生成会话 id：优先 crypto.randomUUID，缺失时退化为足够唯一的字符串。 */
export function newSessionId() {
  try {
    if (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function') {
      return crypto.randomUUID()
    }
  } catch { /* 非安全上下文（http 局域网）可能没有 randomUUID */ }
  return `s-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 10)}`
}

export function readSession(store) {
  const s = safeStore(store)
  if (!s) return ''
  try {
    return s.getItem(SESSION_KEY) || ''
  } catch {
    return ''
  }
}

/** 登录成功后调用：已有则复用（同一次登录里路由切换不会换会话）。 */
export function ensureSession(store) {
  const s = safeStore(store)
  if (!s) return ''
  const cur = readSession(s)
  if (cur) return cur
  const id = newSessionId()
  try {
    s.setItem(SESSION_KEY, id)
  } catch {
    return id
  }
  return id
}

/** 登出时调用：删掉键，下次登录就是一个新会话。 */
export function clearSession(store) {
  const s = safeStore(store)
  if (!s) return
  try {
    s.removeItem(SESSION_KEY)
  } catch { /* 忽略 */ }
}
