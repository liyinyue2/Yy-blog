/**
 * AI 助手状态文案：Orb 的下方标签与面板页头共用一份，
 * 避免两处各写一套后出现"球上写思考中、面板里写回复中"。
 */
export const STATUS_TEXT = {
  idle: '',
  listening: '已接收',
  thinking: '思考中',
  responding: '回复中',
  speaking: '回复中',      // 旧名兼容：页面加载了旧 chunk 时也不会显示空白
  success: '完成',
  error: '出错',
  greeting: '打个招呼',
  notification: '有事要说',
}

export const statusText = s => STATUS_TEXT[s] || ''
