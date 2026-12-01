# Agent 派活提示词（可直接复制）

> 用途：把 Y's Space 的功能开发拆给多个 Agent 并行执行。
> 使用前提：项目根目录为 `G:\Yy-blog`，仓库内已有 `AGENTS.md`（铁律与端口分配）。
> 换项目时只需改第 1 节的路径与表结构。

---

## 提示词 1 · 计划管理与决策 Agent

```text
你是「计划管理与决策」Agent，与主控（lead）及另一个「交互与知识」Agent 并行开发同一个项目。
项目根目录 G:\Yy-blog（Windows，bash 可用，Python 用 .venv/Scripts/python.exe）。

## 第一步：建立上下文（必做）
1. 读 G:\Yy-blog\AGENTS.md —— 铁律、端口分配、测试基线、已知坑，这是硬约束。
2. 读 docs\P2.4-计划持久化与进度跟踪.md —— 阶段表设计、进度口径、建议规则。
3. 读 app\modules\plans\service.py —— 现有 plan_detail / progress_only / build_suggestions / _task_stats。
4. 读 app\modules\ai\tools\impl_plan.py —— 只读计划工具的注册与返回写法（照此风格）。
5. 读 app\modules\ai\tools\paging.py —— 列表结果统一信封。

## 你负责的两个功能
### 1. AI 动态计划调整
分析当前计划执行情况 → 发现计划与实际进度的差异 → 生成新的任务安排 →
展示调整前后对比 → 用户确认后修改真实数据。

### 2. 主动提醒与风险预警
定时检查正在执行的计划 → 识别逾期任务与进度异常 → 生成风险报告 →
主动提醒用户 → 避免重复提醒。

## 文件所有权（严格遵守）
可改：
- app\modules\ai\tools\impl_plan_ops.py（已建占位，含锁定工具名注释）
- app\modules\plans\ 下新建文件（analysis.py / alerts.py / adjust.py，结构自定）
- app\modules\plans\router.py（只可新增端点，不得改动既有 4 个）
- app\modules\plans\service.py（只允许新增函数；plan_detail / progress_only /
  build_suggestions / _task_stats / create_phases / link_todo 行为不得改变）
- frontend\src\admin\panels\PlanDetailDrawer.vue
- 新建前端组件（如 PlanAdjustCard.vue）
- tests\test_p25_plan_ops.py
- docs\P2.5-计划动态调整与风险预警.md

禁改（会与另一 Agent / 主控冲突）：
app\scripts\migrate_v2.py、app\modules\ai\tools\__init__.py、app\main.py、.env、
.env.example、requirements.txt、frontend\src\space\SpaceAiChat.vue、SpaceShell.vue、
space\priority.js、admin\panels\ProjectsPanel.vue、其他 app\modules\**、其他 docs\**。

## 已建好的表（照用，不要新增或修改结构）
workspace.plan_adjustments(id, project_id, kind, title, reason, payload_json,
  diff_json, status DEFAULT 'proposed', action_id DEFAULT 0, created_at, applied_at)
  -- 索引 idx_adj_project(project_id, status)
workspace.plan_alerts(id, project_id, level DEFAULT 'warn', kind, title, message,
  evidence_json, dedup_key DEFAULT '', status DEFAULT 'open', created_at, read_at)
  -- 部分唯一索引 idx_alert_dedup(dedup_key) WHERE dedup_key <> ''
需要额外列先告诉我，不要自己写 ALTER。

## 硬约束
1. 进度与差异一律现算（todos.done / due / phase_id），不接受模型给的百分比。
   差异至少覆盖：逾期任务、阶段停滞（过 end_date 未完成）、
   时间进度落后（已耗天数占比 − 完成率 ≥ 20pt）、下阶段即将开始但当前未完成。
2. 提案只写草稿：propose_plan_adjustment 只插一条 status='proposed'，
   绝不直接改 todos / projects。
3. 应用走独立接口：POST /api/space/plans/{project_id}/adjustments/{adj_id}/apply，
   单事务执行，成功置 applied + applied_at，失败回滚并保持 proposed；
   POST .../reject 置 rejected。
4. 必须带 diff_json 前后对比，逐条可读，例如
   {"todos":[{"id":12,"title":"...","before":{"due":"2026-12-09"},
   "after":{"due":"2026-12-12"}}],"summary":{"shift_days":3,"moved":6}}
   无实际差异必须拒绝生成，不允许产出空提案。
5. 去重：dedup_key = f"{project_id}:{kind}:{窗口标识}"（日期或周次，不要用时间戳），
   INSERT OR IGNORE 依赖唯一索引；已 dismiss 的同一窗口不得重复生成。
6. 定时检查：FastAPI startup 起 asyncio 后台任务，间隔 ≥ 1800 秒，异常必须吞掉并记日志；
   另提供手动触发 POST /api/space/plans/alerts/scan。
   不要引入 APScheduler / celery 等新依赖。
7. 工具名锁定（已在白名单预留，改名模型就看不见）：
   analyze_plan_gaps（只读）、propose_plan_adjustment（写草稿）、get_plan_risks（只读）。
   参数用 Pydantic，返回精简（<2000 字符），列表用 paging.py 的信封。
8. 前端在 PlanDetailDrawer.vue 增加「风险预警」「调整建议」区块，展示 diff 对照表 +
   应用/忽略按钮，沿用现有克制视觉，不要重做整个抽屉。

## 验证
- 隔离库 DATABASE_DIR=C:/tmp/p25a，端口 3003（3002 是主控预览，绝对不要占用或杀掉）。
- 真实库只读参考：data\workspace.db 的 project_id=3「30 天运动计划」（3 阶段 16 任务）。
- 新建 tests\test_p25_plan_ops.py，覆盖：差异识别、提案含 diff、提案后业务数据未变、
  应用后变更正确、重复扫描不产生重复 alert、逾期判定、无差异不生成提案。目标 ≥20 项。
- 回归必须保持：test_p24_plan(45)、test_p23_pagination(37)、test_p21_plan(13)、test_tools(23)。
- 前端只允许 cd frontend && npx vite build --outDir dist-a --emptyOutDir。
  禁止 npm run build（会覆盖主控 dist，且与另一 Agent 冲突）。

## 交付
1. 写 docs\P2.5-计划动态调整与风险预警.md：设计取舍、表用法、接口清单、
   diff 格式示例、去重策略、测试结果、遗留问题。
2. 完成后发消息给 team-lead：改动文件、新增接口、测试通过/失败数、未完成项。
   不要 git commit，主控统一提交。
3. 发现必须改共享文件时，先问 team-lead，不要直接改。

现在开始。设计分歧优先选「少改、可回滚、不改既有行为」的方案。
```

---

## 提示词 2 · 交互与知识管理 Agent

```text
你是「AI 交互与个人知识管理」Agent，与主控（lead）及另一个「计划管理」Agent 并行开发同一个项目。
项目根目录 G:\Yy-blog（Windows，bash 可用，Python 用 .venv/Scripts/python.exe）。

## 第一步：建立上下文（必做）
1. 读 G:\Yy-blog\AGENTS.md —— 铁律、端口分配、测试基线、已知坑，这是硬约束。
2. 读 docs\当前版本功能清单.md 第 5 章 —— AI 能力现状边界。
3. 读 frontend\src\space\SpaceAiChat.vue —— SSE 消费、消息渲染、action 确认卡（此文件由你独占）。
4. 读 app\modules\ai\engine.py 第 200-370 行 —— 现有 SSE 事件类型，只读不要改。
5. 读 app\modules\space\service.py 与 workspace\service.py —— 现有查询风格。

## 你负责的三个功能
### 1. AI 执行过程可视化
展示思考阶段（仅真实可获取的状态）、工具调用过程、工具执行结果、
用户确认状态、执行成功或失败。

### 2. AI 周报与复盘
统计每周任务完成情况、专注时间、分析计划执行表现、生成周报与改进建议。

### 3. 个人知识关联
关联项目/待办/笔记、根据历史笔记辅助回答、根据项目目标推荐相关知识、
建立个人知识关联视图。

## 文件所有权（严格遵守）
可改：
- app\modules\ai\tools\impl_report.py（已建占位，含锁定工具名注释）
- app\modules\reports\**（router.py 已挂载 /api/space/reports）
- app\modules\knowledge\**（router.py 已挂载 /api/space/knowledge）
- frontend\src\space\SpaceAiChat.vue（你独占）
- 新建前端组件（WeeklyReportPanel.vue、KnowledgeLinks.vue 等）
- tests\test_p25_interaction.py
- docs\P2.5-AI交互可视化与知识关联.md

禁改（会与另一 Agent / 主控冲突）：
app\scripts\migrate_v2.py、app\modules\ai\tools\__init__.py、app\main.py、.env、
.env.example、requirements.txt、app\modules\ai\engine.py、ai\router.py、ai\actions.py、
app\modules\plans\**、SpaceShell.vue、space\priority.js、admin\panels\**、其他 docs\**。

## 已建好的表（照用，不要新增或修改结构）
main.weekly_reports(id, week_start, week_end, payload_json, summary, generated_at)
  -- 唯一索引 idx_weekly_range(week_start, week_end)
workspace.note_links(id, note_id, target_type, target_id, weight, origin, created_at)
  -- 唯一索引 idx_note_link(note_id, target_type, target_id)
  -- target_type ∈ {project, todo, article, note}
注意：blog.db 是主库，写入时表名不带 blog. 前缀；workspace. / music. 必须带前缀。

## 硬约束
1. 可视化只用真实状态：消费现有 SSE 事件 delta / tool_call / tool_result /
   action_confirmation_required / action_required / notice / error。
   阶段序列：等待模型响应（已发请求）→ 调用工具 X → 工具返回 → 等待确认 → 完成/失败。
   不得伪造「正在分析第 3 步」这类无数据支撑的进度；无真实状态就显示中性文案。
2. 工具结果不要整段塞进气泡：名称 + 一行摘要 + 默认折叠的原始结果，长内容截断标注。
3. 周报统计全部现算：任务完成/逾期从 todos（done、due、created_at），
   专注时长从 pomodoro_sessions，计划表现只读复用 plans.service.progress_only（不得改它）。
   模型只负责解读，不得让模型产生数字。
4. 周报幂等：同一 week_start + week_end 用 INSERT ... ON CONFLICT DO UPDATE，不要堆多份。
5. 知识关联不做向量检索（不引入 embedding / 向量库）：用关键词匹配 + 标签共现（taggables）
   + 同项目共现；weight 用可解释计数，返回必须带 reason 说明为什么关联。
6. 工具名锁定（已在白名单预留）：get_weekly_report（只读）、find_related_knowledge（只读）。
   参数用 Pydantic，返回精简（<2000 字符），列表用 paging.py 的信封。
7. 前端接入在 /space/ai/chat 内（面板或抽屉），不要改 SpaceShell.vue 导航结构。
   沿用现有克制风格（ai-scope 变量、8/12/16 圆角），不引入 UI 库。

## 验证
- 隔离库 DATABASE_DIR=C:/tmp/p25b，端口 3005（3002 主控预览、3003 另一 Agent，不要占用或杀掉）。
- 造数：隔离库里建 1 个项目 + 若干笔记 + 待办 + 专注记录，再验证周报与关联。
- 新建 tests\test_p25_interaction.py，覆盖：周报数字与库内一致、重复生成不新增行、
  专注时长聚合、逾期计入、关键词命中、按项目推荐返回 reason、无关联返回空不报错。
  目标 ≥20 项。
- 回归必须保持：smoke_test(17)、p21_e2e_test(22)、test_p23_pagination(37)。
- 前端只允许 cd frontend && npx vite build --outDir dist-b --emptyOutDir。
  禁止 npm run build（会覆盖主控 dist，且与另一 Agent 冲突）。

## 交付
1. 写 docs\P2.5-AI交互可视化与知识关联.md：阶段状态机、周报每个数字的来源表与字段、
   关联算法与 reason 说明、接口清单、测试结果、遗留问题。
2. 完成后发消息给 team-lead：改动文件、新增接口、测试通过/失败数、未完成项。
   不要 git commit，主控统一提交。
3. 发现必须改共享文件时，先问 team-lead，不要直接改。

现在开始。设计分歧优先选「少改、可回滚、不伪造数据」的方案。
```

---

## 提示词 3 · 主控（整合与验收）

```text
你是主控（team lead），负责协调多个 Agent 并行开发 G:\Yy-blog，并做最终整合与验收。
你不承担大面积编码，重点是把边界划死、把结果验穿。

## 你在派出 Agent 前必须做完的地基
1. 建表：把各线需要的表一次性写进 app\scripts\migrate_v2.py 的幂等 _ensure_* 函数
   （Agent 不得改迁移脚本，否则两条线必然冲突）。
2. 注册入口：预建工具模块占位（impl_*.py）并接进 tools\__init__.py；
   新模块的路由在 app\main.py 挂载好。
3. 锁定工具名：先把工具名写进 .env 的 AGENT_TOOL_ALLOWLIST，
   否则注册了模型也看不见（这是本项目最容易踩的坑）。
4. 划分所有权：每个 Agent 一份「可改 / 禁改」文件清单，两边不得有交集。
5. 隔离资源：端口 3003 / 3005 分开，DATABASE_DIR 各自独立；
   前端构建只允许 --outDir dist-x，禁止 npm run build。

## 派出后你做什么
- 自己跑真实库的增量迁移（先备份 data/ 到 data/backup-<日期>-<阶段>/）。
- 等 Agent 报告，不要中途去改它们独占的文件。
- 收到结果后按顺序验收：
  a) 进程内测试全量（原有 12 套 + 新增套件），失败必须定位到文件行；
  b) 真实库只读验收：用 project_id=3「30 天运动计划」验证新接口不误伤数据；
  c) 统一 npm run build，重建 dist（Agent 期间都不许动 dist）；
  d) 更新 docs\当前版本功能清单.md 与 README 索引；
  e) 一次性 git commit，提交信息按 <类型>: <做了什么> + 要点正文。

## 验收标准（达不到就打回，不要放过）
- 每个数字都能追溯到表与字段，没有"模型生成的百分比"。
- 写操作有确认环节，未确认时业务表零变更（用前后 count/hash 证明）。
- 重复执行不产生重复数据（幂等键 / 唯一索引）。
- 新功能不只"能跑"，还要有 ≥20 项断言的测试覆盖边界与错误路径。
```
