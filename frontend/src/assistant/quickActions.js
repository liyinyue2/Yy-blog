/**
 * 六条快捷操作（定义与 UI 分离，方便将来加/改）
 *
 * 原则：每条都必须能被**真实工具**接住 —— 它们走的是和手打一样的 `send()`
 * 管线（真实 SSE、真实工具调用、真实数据）。不做"点了给个假回答"的假动作。
 */
export const QUICK_ACTIONS = [
  {
    key: 'today',
    label: '今日计划',
    text: '帮我看看今天的计划：哪些待办今天到期、哪些已经逾期，我该先做哪个？',
  },
  {
    key: 'risks',
    label: '检查任务风险',
    text: '检查一下我当前的任务风险：逾期、临期、长期挂起的都列出来',
  },
  {
    key: 'projects',
    label: '分析项目进度',
    text: '分析一下我各个项目当前的进度、阶段状态和风险',
  },
  {
    key: 'learning',
    label: '制定学习计划',
    text: '帮我制定一个学习计划：先看看我的项目和笔记，再给分阶段的安排',
  },
  {
    key: 'weekly',
    label: '总结本周',
    text: '帮我复盘这一周：任务完成情况、专注时长和计划执行表现，并给出改进建议',
  },
  {
    key: 'free',
    label: '自由对话',
    text: '',
  },
]

export const actionOf = key => QUICK_ACTIONS.find(a => a.key === key) || null
