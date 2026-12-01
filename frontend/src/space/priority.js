/**
 * 待办优先级：全站唯一映射。
 * 取值规范固定为 0 普通 / 1 重要 / 2 紧急，与数据库、Pydantic Schema 保持一致，
 * 前端只做展示，不参与取值改写。
 */
export const PRIORITIES = [
  { value: 0, label: '普通', tone: 'normal' },
  { value: 1, label: '重要', tone: 'important' },
  { value: 2, label: '紧急', tone: 'urgent' },
]

export function priorityOf(value) {
  const n = Number(value)
  return PRIORITIES[Number.isFinite(n) && PRIORITIES[n] ? n : 0]
}
