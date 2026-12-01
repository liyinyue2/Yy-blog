# P0 第二阶段：真实模型联调报告

**执行时间**：2026-11-30 15:31–15:45
**结论**：**真实模型联调未能执行**（无可用模型端点），其余 7 项静态核查与回归全部完成。
**原则遵守**：未用任何 Mock 结果冒充真实模型结果。

---

## 一、配置与端点核查

| 检查项 | 结果 |
|---|---|
| `.env` 中 `AI_API_KEY` / `AI_BASE_URL` / `AI_MODEL` | **三项全部缺失**（`.env` 只有 ENV / BASE_URL / JWT_SECRET / ADMIN_USERNAME / ADMIN_PASSWORD / CORS_ORIGINS） |
| 环境变量中的 AI 配置 | 无 |
| Ollama（本地） | 已安装、可启动，但 `/api/tags` 返回空；`llama3` manifest 存在而 blobs 不完整，`api/generate` 报 `model 'llama3' not found` |
| 常见本地端口探测 | `:11434` `:1234` `:8080` `:8000` 的 `/v1/models` **全部无响应** |
| 结论 | **不存在任何可用的 OpenAI 兼容模型端点**，无法进行真实模型调用 |

**因此：场景 1–6 全部未执行**（需要模型决策），不提供任何"模拟"结论。

---

## 二、已完成的可验证部分（真实执行证据）

### 2.1 §四 附加检查（7 项）

| # | 检查 | 证据 |
|---|---|---|
| 1 | P0 是否意外启用写入工具 | 否。注册表中非只读工具：**无** |
| 2 | `AGENT_ALLOW_WRITE` | **False**（默认值），且已写入 `.env` 显式声明 `AGENT_ALLOW_WRITE=0` |
| 3 | `AGENT_TOOL_ALLOWLIST` | **修正前为空**（意味着暴露全部 6 个只读工具，含另一位 agent 新增的 `focus_summary`）→ 已在 `.env` 设为 5 个授权工具，验证后 `registry.names()` = `['search_space','list_todos','list_projects','list_pomodoro','list_files']` |
| 4 | 3003 代码版本 | `git HEAD = 48ddb8d`（v4.4.4 合入 main）；工作区另有 P0 未提交改动（ai/、4 个 service、config、SpaceAiChat） |
| 5 | service 抽取是否影响原 CRUD | 隔离库实测：创建/更新/删除待办 200、创建/删除笔记 200、番茄钟 200、书签 200；`due` 格式错误仍 400、`priority=9` 仍 422 |
| 6 | 线程池超时后任务是否仍在跑 | **是**。`AGENT_TOOL_TIMEOUT=1`，调用在 **1.01s** 返回超时错误，但任务在调用返回时**尚未结束**，2.5 秒后自行完成 |
| 7 | P1 文件是否导致写工具被注册 | 否。`AGENT_ALLOW_WRITE=False` 时 `register_write_tools()` 不会被调用；`actions.py` 仅在写工具执行时创建待确认记录，当前不可达 |

### 2.2 冒烟回归

隔离实例（`C:/tmp/p0-data`）跑 `tests/smoke_test.py`：**17 通过 / 0 失败**。

### 2.3 真实数据库查询（不经模型，直接调工具）

对**真实库 `data/`** 调用 5 个工具：

```
list_todos      ok=False  62ms  {"error": "执行失败：OperationalError"}
list_projects   ok=True    0ms  条数=0
list_pomodoro   ok=False   0ms  {"error": "执行失败：OperationalError"}
list_files      ok=True    0ms  条数=0
search_space    ok=True    0ms  命中=0
```

**定位结果**：真实库 `todos` / `pomodoro_sessions` **缺少 `project_id` 列**，而当前磁盘代码（含另一位 agent 的 v4.6 改动）已依赖该列。
在**数据副本**上执行启动迁移后：

```
迁移后 todos: [..., 'project_id']
迁移后 pomodoro: [..., 'todo_id', 'project_id']
list_todos ok=True / list_pomodoro ok=True
```

**结论**：不是代码缺陷，而是「真实库尚未执行 v4.6 迁移」。应用重启时会自愈，但**当前 `data/` 处于落后状态**，任何绕过启动的服务端调用都会失败。

> 注：真实库本身是空数据（0 条待办/项目/文件），因此查询结果为空是真实情况，而非工具故障。

### 2.4 场景 7（上游报错）——这一项用**真实错误**验证了

把上游指向不可用的 Ollama（真实 404，非 Mock），前端收到的 SSE：

```
data: {"ok": true, "conversation_id": 38}
data: {"delta": "[上游错误 404] {\"error\":{\"message\":\"model 'llama3' not found\"...}}"}
data: [DONE]
```

**行为判定**：不崩溃、有明确提示，但**错误混在助手正文里**，且会被当作助手消息落库。建议改为独立的 `type: "error"` 事件（见 §五）。

---

## 三、按类别汇总

### 3.1 Mock 测试结果（上一阶段，非本轮）
`tests/agent_p0_test.py` 14/14 通过（含分片、坏参数、幽灵工具、超轮、超时、异常、非管理员）。
本轮**未重复使用 Mock**，也未把 Mock 结果计入真实模型结论。

### 3.2 真实模型调用结果
**未执行**——无可用模型端点。场景 1–6 全部待测。

### 3.3 真实数据库查询结果
- 5 个工具对真实库的直查：3 个成功（均为空数据）、2 个因缺列失败；
- 缺列原因已定位为迁移未执行，迁移后恢复；
- 真实库当前为**空库**（0 待办 / 0 项目 / 0 文件 / 0 专注记录）。

### 3.4 前端实际展示结果
**未验证**（无真实模型驱动）。此前 Mock 联调中已确认：工具胶囊显示"调用中→完成 · 耗时"、确认卡可点，但那属于 Mock 证据，不计入本轮。

### 3.5 尚未通过的测试
- 场景 1 普通对话不调工具
- 场景 2 查询待办调用 `list_todos`
- 场景 3 查询项目调用 `list_projects`
- 场景 4 同时查项目与待办（多工具）
- 场景 5 查询不存在数据时不编造
- 场景 6 模型请求无效工具时被拒
- 前端在真实模型下的展示

### 3.6 需要修改的代码（建议，本轮未实施）

| # | 问题 | 建议 |
|---|---|---|
| 1 | 上游错误混入 `delta`，会被落库为助手消息 | 新增 `{"type":"error","message":...}` 事件；旧前端仍能通过 `delta` 兜底 |
| 2 | 工具超时后线程仍在后台跑（占用 worker） | 记录"超时后台任务"指标；长任务工具改为独立进程池或加取消令牌 |
| 3 | 真实库落后于代码（缺 `project_id`） | 下次启动即自愈；如不希望重启，可单独执行 `python -m app.scripts.migrate_v2` |
| 4 | `AGENT_TOOL_ALLOWLIST` 默认空=全量暴露 | 已在 `.env` 收敛为 5 个；建议 `.env.example` 同步补默认值 |

---

## 四、解封条件（二选一）

1. **提供云端密钥**（推荐，支持 Tool Calling 且稳定）：
   ```
   AI_API_KEY=sk-xxx
   AI_BASE_URL=https://api.deepseek.com/v1
   AI_MODEL=deepseek-chat
   ```
2. **授权下载本地工具型模型**（约 2GB，CPU 推理，7 个场景预计 10–20 分钟）：
   `ollama pull qwen2.5:3b` 或 `llama3.2:3b`（二者均支持 tools）

具备任一条件后，我会在 3003 隔离实例跑完场景 1–7，逐条记录 `finish_reason`、`tool_calls`、工具结果与前端展示。

---

## 五、当前环境状态

- 3003 隔离实例：已停止
- Ollama：已停止
- 3002：仍在运行（**旧代码**，14:37 启动），未改动
- 真实库：未写入任何测试数据（CRUD 回归全部在 `C:/tmp/p0-data` 隔离副本上完成）
