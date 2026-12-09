/**
 * 页面上下文上报（前端只传"标识"，一个数字都不传）
 *
 * 后端 `assistant/context.py:ROUTES` 是唯一的事实源；本文件的 `ROUTES`
 * 是它的**前端镜像**，两边必须一致 —— `tests/test_p30_inbox_contract.py`
 * 会读这两个文件比对，缺一个就红。
 *
 * 去重：同一 (route, entity_id) 在一次会话内只上报一次（内存 Set）。
 * 用户来回切页不该刷接口；后端还有 dedup_key 兜底，但没必要浪费请求。
 */
import { api, isAuthed } from '../api/client'
import { ensureSession } from './session'

/** route name → 是否允许带实体 id（必须与后端 allowlist 完全一致） */
export const ROUTES = {
  'space-dashboard': { entity: false },
  'space-todos': { entity: false },
  'space-projects': { entity: true },
  'space-site-projects': { entity: true },
  'space-notes': { entity: true },
  'space-pomodoro': { entity: false },
  'space-ai-chat': { entity: false },
  'space-ai-config': { entity: false },
}

const reported = new Set()
const lastResult = { skipped: '', at: 0 }

export const reportedKeys = () => Array.from(reported)
export const resetReported = () => reported.clear()
export const lastReport = () => ({ ...lastResult })

/** 从路由里取实体 id：只认主键，不认任何统计值。 */
export function entityOf(route) {
  const params = (route && route.params) || {}
  const query = (route && route.query) || {}
  const raw = params.project_id || params.id || params.note_id
    || query.project || query.project_id || query.note_id || 0
  const id = Number(raw)
  return Number.isFinite(id) && id > 0 ? Math.floor(id) : 0
}

export function keyOf(name, entityId) {
  return `${name}:${entityId || 0}`
}

/**
 * 上报一次页面上下文。
 * 返回 {ok, skipped}；skipped 取值：unsupported_route / duplicate / unauthenticated。
 * **不抛异常、不弹错误**：上下文是锦上添花，失败就当没发生。
 */
export async function reportContext(route, { force = false } = {}) {
  const name = (route && route.name) || ''
  const spec = ROUTES[name]
  if (!spec) return { ok: false, skipped: 'unsupported_route' }
  if (!isAuthed()) return { ok: false, skipped: 'unauthenticated' }

  const entityId = spec.entity ? entityOf(route) : 0
  const key = keyOf(name, entityId)
  if (!force && reported.has(key)) return { ok: true, skipped: 'duplicate' }
  reported.add(key)

  const sessionId = ensureSession()
  const r = await api('/api/assistant/context', {
    method: 'POST',
    body: JSON.stringify({ route: name, entity_id: entityId || 0, session_id: sessionId }),
  })
  lastResult.skipped = r.ok ? ((r.data && r.data.skipped) || '') : `http_${r.status}`
  lastResult.at = Date.now()
  // 这些情况不算"报过了"，下次进页面还要再试：
  // - 5xx：服务端异常
  // - no_entity：这次没有可说的（例如项目列表页还没有带计划的项目）
  // - preference:*：偏好当时关着，后端一条事件都没入库；用户中途打开开关后
  //   同一会话再进这个页面必须能重新上报，否则要刷新页面才生效
  const skipped = lastResult.skipped
  if ((!r.ok && r.status >= 500) || skipped === 'no_entity'
      || skipped.startsWith('preference:')) reported.delete(key)
  return { ok: r.ok, skipped: lastResult.skipped, data: r.data }
}
