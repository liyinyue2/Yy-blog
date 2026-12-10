# S3 增量7：AI 工作流（flows）

> 2026-12-10。功能清单 §八 最后一个占位 `/space/ai/flows` 销账；至此 §八 七个分区与 §十 两条已知限制全部实装。

## 改了什么

- **后端**
  - 新增 `app/modules/flows/`：`service.py`（流程 CRUD、步骤校验、顺序执行、运行历史、调度 set/due、级联删除）+ `router.py`（prefix `/api/space/ai/flows`，全 require_admin；静态路径 /runs、/schedules 先于 /{flow_id} 注册）。
  - 表（blog 库，`migrate_v2._ensure_flows_schema` 幂等）：`ai_flows`（name UNIQUE、stop_on_error、steps_json）、`ai_flow_runs`（flow_id、trigger manual/schedule、status ok/failed/partial、detail_json）、`ai_flow_schedules`（flow_id UNIQUE、interval_minutes、enabled、next_run_at、last_run_at、last_status）。
  - 步骤模型：`{kind: tool|note}`；tool 步骤工具名必须命中注册表暴露集、args 必须对象；note 步骤非空。校验失败 ValueError→422。
  - 执行：tool 步骤复用 `ai.tools.executor.execute_tool`（注册表 + 参数校验 + 5s 超时 + 审计，ip="flows"），note 步骤只记录文字；stop_on_error=1 首败即停后续标 skipped→status failed；=0 跑完有败→partial。
  - 定时触发：`app/main.py` lifespan 起 `_flow_scheduler` 后台任务，每 60s 调 `service.run_due_schedules()`（enabled 且 next_run_at<=now 的流程执行并推进 next_run）；tick 异常只 continue，绝不死。
- **前端**
  - 新建 `frontend/src/space/SpaceFlows.vue`：左流程列表 + 右编辑器（名称、首败即停开关、步骤行：类型/工具/参数 JSON 或备注、加步/删步）、保存、立即运行、定时调度（间隔分钟+启用）、运行历史（时间/触发方式/状态/步骤摘要）。
  - `router.js`：`ai/flows` 占位换实路由 `space-ai-flows`。

## 为什么这样做

- 不新造执行通道：tool 步骤直接复用 chat 同一 executor，超时/审计/参数校验口径与对话工具完全一致，避免两套语义。
- 调度用进程内 60s tick 而非引入 APScheduler/cron：个人量级流程数极少，tick 足够；且 tick 只读 DB 调度表，无外部依赖。代价：进程重启后到点的触发会顺延到下个 tick（可接受，已记录）。
- steps 用 JSON 列而非子表：流程整体保存/整体校验，无单步查询需求，少两张表少一堆 join。

## 怎么验证

- `tests/test_s3_flows.py` **42/0**：migrate 幂等、重名/空步骤/未知工具/未知类型/空 note/args 非对象 422、run ok/failed/partial/skipped、运行历史、调度 set/due/enabled/间隔下限、删除级联、HTTP 401 六端点、登录后 CRUD+run+调度往返、删除后 404。隔离库硬闸门。
- 构建绿（633ms）；UI 契约 69/0。
- 3002 重启后 `.run/probe_flows.py`：UI 新建「探针晨检」→ 保存 → 立即运行 → note「运行完成：ok」→ 运行历史 1 行；截图 `.run/flows-page.png` 目检通过。

## 遗留

- 进程重启会丢失未到点的 tick（顺延），未做持久化补跑。
- 步骤无重排序（只可删了重加）。
- 调度间隔最小 1 分钟；无 cron 表达式。
- 本轮全部改动仍未提交（feat/ui-liquid-glass-2026-12-09 分支）。
