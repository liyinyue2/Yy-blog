# Y's Space v4.4.4 · P0 只读 Agent 验收报告

**授权范围**：5 个只读工具、最多 5 轮、SSE 向后兼容、白名单 + Schema 校验、零模型侧身份注入
**验收时间**：2026-11-30
**结论**：**P0 通过**（14/14 场景测试通过，17/17 冒烟通过）

---

## 一、七步实施映射（每步的文件与原理）

### 第一步：tools 定义与 Tool Calling 响应解析
**文件**：`app/modules/ai/engine.py`（`iter_upstream`、`_merge_call`）

- 请求体在 `with_tools` 为真时追加 `tools`（由 Registry 生成）与 `tool_choice: "auto"`；
- 流式解析按 `tool_calls[].index` 归并：`id` 取首个非空值，`name` 分片累加（已存在则不重复追加），`arguments` 字符串逐片拼接；
- 新增 `finish_reason` 捕获（`stop` / `tool_calls` / `length`），作为解析结果的一致性校验。

**关键点**：`[DONE]` 之外的非法 JSON 帧会被跳过；上游 HTTP 错误转为可读文本事件，不会污染工具结果。

### 第二步：Tool Registry 与 Tool Executor
**文件**：`app/modules/ai/tools/registry.py`、`app/modules/ai/tools/executor.py`、`app/modules/ai/guard.py`

- `ToolSpec`：名称 / 描述 / Pydantic 参数模型 / handler / readonly；`openai_schema()` 由 Pydantic 自动生成 JSON Schema（避免手写漂移）；
- `Registry.enabled()`：按 `AGENT_TOOL_ALLOWLIST` 过滤，**同时作用于发给模型的 schema 与执行前 guard**，做到"看不到"与"执行不了"一致；
- `Executor`：线程池执行 + 5 秒超时（超时不阻塞进程）、`ValueError` 人话直传、其余异常归一为 `执行失败：类型名`（不泄露堆栈）、结果裁剪（列表最多 10 条 / 全文最多 2000 字符）、每次调用写审计；
- `Guard`：身份（admin）→ 注册表 → 白名单 → 阶段（写工具需 `AGENT_ALLOW_WRITE`）。

### 第三步：5 个只读工具及业务查询逻辑
**文件**：`app/modules/ai/tools/impl_read.py` + 四个 service

| 工具 | 业务层 | 说明 |
|---|---|---|
| `search_space` | `space/service.py` | 跨 6 类聚合搜索，正文截断 120 字 |
| `list_todos` | `workspace/service.py` | 支持状态筛选，返回精简字段 |
| `list_projects` | `projects/service.py` | 含 tech_stack 反序列化 |
| `list_pomodoro` | `space/service.py` | 含今日完成数 |
| `list_files` | `cloud/service.py` | 仅元信息，**不暴露下载** |

按授权第 9 条只抽取了 P0 需要的读函数（4 个 `service.py`），未重构既有业务模块。

### 第四步：Agent Engine 循环
**文件**：`app/modules/ai/engine.py`（`agent_stream`）

- 最多 `AGENT_MAX_ROUNDS = 5` 轮；最后一轮**收回 tools**（`with_tools=False`），并拒绝执行该轮模型仍返回的工具调用；
- 单请求工具调用总数上限 `AGENT_MAX_TOOL_CALLS = 6`；
- 每轮把"助手消息 + 工具调用"与"工具结果"按标准格式回灌，驱动下一轮；
- 写工具不执行，只登记待确认动作（P1 能力，P0 默认不注册）。

### 第五步：SSE 事件扩展（向后兼容）
**文件**：`app/modules/ai/router.py`、`engine.sse()`

```
data: {"ok": true, "conversation_id": 2}        ← 与旧版完全一致
data: {"delta": "文本增量"}                      ← 与旧版完全一致（旧前端只认这个）
data: {"type": "tool_call", ...}                 ← 新增
data: {"type": "tool_result", ...}               ← 新增
data: {"type": "notice", ...}                    ← 新增（轮次/解析异常提示）
data: [DONE]
```

旧前端 `if (evt.delta)` 分支不受影响，未知类型静默忽略。

### 第六步：前端展示
**文件**：`frontend/src/space/SpaceAiChat.vue`

- 解析逻辑按事件 `type` 分发，`delta` 走原文渲染；
- 助手气泡下渲染工具胶囊：`工具名 · 调用中 / 完成 · 耗时`，失败显示红色；
- 正文仍是文本插值（无 `v-html`），不引入 XSS 面。

### 第七步：测试
**文件**：`tests/agent_p0_test.py`（14 项）、`tests/smoke_test.py`（17 项）

---

## 二、测试证据（真实执行结果）

运行环境：独立数据目录 `C:/tmp/p0-data`（3 条 fixture 待办）、mock 上游（模拟 tool_calls 分片与异常分支）、
实例参数 `AGENT_ALLOW_WRITE=0`、`AGENT_TOOL_ALLOWLIST=5 个只读工具`。

```
P0 验收 → http://127.0.0.1:3003
  PASS  ① 纯文本对话（无工具调用）
  PASS  ② 模型调用单个工具并回灌结果
  PASS  ②b 最终回答基于工具结果
  PASS  ③ 连续调用两个工具
  PASS  ④ 分片 tool_calls 正确累积
  PASS  ⑤ 非法参数被 Schema 拒绝
  PASS  ⑥ 不存在的工具被拒绝
  PASS  ⑦ P0 下写工具不可见/不可执行
  PASS  ⑧ 超过轮次上限被强制收尾
  PASS  ⑨ 首帧与 delta 事件保持旧协议
  PASS  ⑩ 工具参数不含 user_id（身份只来自认证上下文）
  PASS  ⑪ 非管理员调用工具被拒绝
  PASS  ⑫ 工具超时被拦截且不抛异常
  PASS  ⑬ 工具异常被归一化为错误（不泄露堆栈）

结果：14 通过 / 0 失败
```

冒烟回归（同一实例）：`17 通过 / 0 失败`（首页、公开接口、401 边界、登录、refresh 冒充 access、审计、CSP）。

**分片用例细节**：mock 把 `id`、`name`（`list_` + `todos`）、`arguments`（`{"lim` + `it` + `": 2, "done": -1}`）拆成三帧下发；引擎合并结果为 `list_todos` + `{"limit": 2, "done": -1}`，参数与预期完全一致。

---

## 三、本轮发现并修正的偏差

| # | 授权要求 | 修正前 | 修正后 |
|---|---|---|---|
| 1 | 最多 5 轮 | `AGENT_MAX_ROUNDS = 4` | 改为 5 |
| 2 | 检查 `finish_reason` | 刻意忽略，只以"是否收到 tool_calls"判断 | 捕获并在收尾时兜底：`tool_calls` 却无可解析调用 → 明确提示；`length` → 截断提示 |
| 3 | 工具白名单 | 只能靠代码注册控制 | 新增 `AGENT_TOOL_ALLOWLIST`，schema 与 guard 双向生效 |
| 4 | P0 禁止写工具 | 写工具默认注册 | `AGENT_ALLOW_WRITE` 默认 **False**（P1 能力需显式开启） |
| 5 | 限流影响验收 | 固定 60s/10 次 | 改为 `AI_RATE_WINDOW` / `AI_RATE_MAX` 可配置（默认值不变） |

---

## 四、未完成 / 无法验证的事项（如实说明）

1. **多用户数据隔离：无法测试**。系统当前只有单一 `admin` 角色，`ai_conversations` 表无 `user_id`，`files.uploader_id` 未参与查询过滤。这不是本次引入的问题，而是既有设计前提（单用户个人站）。若要多用户，必须先加 `ai_conversations.user_id` 并在所有工具 SQL 中强制过滤——属独立方案，需你批准。
2. **真实模型未验证**。`.env` 无 `AI_API_KEY`，全部证据来自 mock 上游；协议、分片、异常分支已验证，但"模型是否会选对工具"未测。
3. **重复相同工具调用不去重**。同一 `name + args` 连续出现时会重复执行（只读无副作用，但消耗配额）。真实模型很少触发，未在 P0 处理。
4. **数据库**：P0 本身**零迁移**（只读，无 schema 变更）。仓库中已有的 `ai_tool_calls` 表来自上一阶段 P1，启动时仍会创建；如需严格回到 P0 状态需单独回退，未擅自删除。
5. **运行中的 3002 实例仍是旧代码**（14:37 启动，无 `--reload`），且另一位 agent 的 v4.6 改动已落盘但未生效。是否重启由你决定。

---

## 五、文件清单

**新增**：`app/modules/ai/{engine,context,guard,actions}.py`、`app/modules/ai/tools/{__init__,registry,executor,impl_read}.py`、`app/modules/{workspace,projects,space,cloud}/service.py`、`tests/agent_p0_test.py`、`tests/smoke_test.py`（P1 另含 `impl_write.py`）
**修改**：`app/core/config.py`、`app/main.py`、`app/modules/ai/router.py`、四个业务 router（读/写路径改调 service）、`frontend/src/space/SpaceAiChat.vue`、`deploy/{Dockerfile,nginx.conf}`、`README.md`
