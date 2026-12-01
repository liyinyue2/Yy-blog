# AI 系统架构说明

> 适用版本：v4.4.4 + AI 能力（P0 只读 Agent / 配置中心）
> 代码位置：`app/modules/ai/`、`app/modules/{workspace,space,projects,cloud}/service.py`

---

## 一、总体结构与请求时序

```
浏览器（Vue）
   │  ① POST /api/space/ai/chat  (SSE)
   ▼
FastAPI  router.py
   │  ② require_admin 鉴权 → rate_hit 限流
   │  ③ config_store.effective()  ← 每次请求都读，保证配置热生效
   ▼
engine.agent_stream()
   │  ④ context.build_messages()  系统提示 + 历史裁剪
   │  ⑤ iter_upstream()           POST {base}/chat/completions（stream=true, tools）
   │  ⑥ 解析 delta / tool_calls / finish_reason
   │  ⑦ guard.require_tool_access()  四道门
   │  ⑧ executor.execute_tool()      线程池 + 超时 + 结果裁剪
   │  ⑨ 工具结果回灌 messages，进入下一轮（最多 5 轮）
   ▼
SSE 事件流（delta / tool_call / tool_result / notice / error / [DONE]）
   │
   └→ 文本落库 ai_messages，工具调用落库 ai_tool_calls
```

关键设计：**每一次 AI 请求都重新解析配置**，所以后台「保存并启用」后无需重启进程。

---

## 二、模型配置中心（config_store.py / config_router.py）

**职责**：保存外部推理服务器的连接信息，并对外提供"当前生效配置"。

| 维度 | 实现 |
|---|---|
| 存储 | 复用 `settings` 键值表（键前缀 `ai_`），**无新增表、无迁移** |
| 优先级 | `ai_enabled=1` → 数据库为准；否则 → 环境变量（`AI_BASE_URL` / `AI_MODEL` / `AI_API_KEY`） |
| 密钥 | Fernet（AES-128-CBC + HMAC）加密后存 `ai_api_key_enc`（形如 `v1:gAAA…`）；主密钥来自独立环境变量 `AI_CONFIG_ENCRYPTION_KEY`（≥16 字符），**绝不入库** |
| 密钥语义 | 空输入 = 保留原值；`clear_key=true` 才清除；数据库启用时**不回落**环境变量密钥 |
| 校验 | 仅 http/https；禁止 `user:pass@`；URL ≤300 字；超时 5–300 秒 |
| 对外视图 | 只回 `has_key` 布尔，任何接口都不返回明文密钥 |

**接口**（全部 `require_admin`）

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/space/ai/config` | 读当前配置（无密钥） |
| PUT | `/api/space/ai/config` | 保存（`activate` 决定是否启用） |
| POST | `/api/space/ai/config/reset` | 删除库内配置，回退环境变量 |
| POST | `/api/space/ai/models` | 仅取模型列表 |
| POST | `/api/space/ai/test/connection` | 测试连接 |
| POST | `/api/space/ai/test/chat` | 测试普通对话 |
| POST | `/api/space/ai/test/tool-calling` | 测试 Function Calling |

测试接口支持传入"草稿参数"（未保存也能测），不传则用当前生效配置。

---

## 三、Agent Engine（engine.py）

**职责**：把"模型—工具—模型"的循环跑起来，并把结果转成 SSE。

| 预算 | 默认值 | 配置项 |
|---|---|---|
| 最大轮次 | 5 | `AGENT_MAX_ROUNDS` |
| 单请求工具调用总数 | 6 | `AGENT_MAX_TOOL_CALLS` |
| 单工具执行超时 | 5 秒 | `AGENT_TOOL_TIMEOUT` |
| 上游请求超时 | 60 秒 | `AI_TIMEOUT`（可被数据库配置覆盖） |
| 上游响应体积上限 | 512 KB | `AI_MAX_RESPONSE_BYTES` |

**收尾策略**：最后一轮收回 `tools`，若模型仍返回工具调用则**拒绝执行**并给出提示，避免"最后一轮又发起新调用"。

**分片处理**：按 `tool_calls[].index` 归并；`id` / `name` / `arguments` 三类片段都经 `_accumulate()` 处理，兼容增量式、累计式重发、重复发送三种上游风格。

**端点拼接**：`endpoint_url(base, path)` 会剥掉用户误填的 `/chat/completions`、`/models` 后缀，避免拼出双路径。

---

## 四、Tool Registry（tools/registry.py）

**职责**：工具的唯一事实源——名称、描述、参数模型、处理器、是否只读。

```python
ToolSpec(name, description, args_model: type[BaseModel], handler, readonly=True)
```

- **JSON Schema 由 Pydantic 模型自动生成**（`openai_schema()`），不手写，避免与校验逻辑漂移；
- **白名单**：`registry.enabled()` 按 `AGENT_TOOL_ALLOWLIST` 过滤，作用于两处——发给模型的 schema、以及执行前的 Guard，保证"看不到 = 执行不了"；
- **写工具**：仅当 `AGENT_ALLOW_WRITE=1` 时 `impl_write` 才会被导入注册；默认 False，模块根本不加载。

---

## 五、Tool Executor（tools/executor.py）

| 机制 | 行为 |
|---|---|
| 执行 | `ThreadPoolExecutor(max_workers=4)`，避免慢工具阻塞事件循环 |
| 超时 | 5 秒后返回超时错误（**注意**：超时只是不再等待，Python 线程无法强杀，任务仍会在后台跑完） |
| 参数校验 | 用工具自带的 Pydantic 模型校验，失败返回"参数校验失败" + 字段明细 |
| 异常归一 | `ValueError` 直接透传人话；其他异常归一为 `执行失败：<类型名>`，**不泄露堆栈** |
| 结果裁剪 | 列表最多 10 条（附 `note` 说明总数）、文本最多 2000 字 |
| 审计 | 每次调用写 `audit.log`（工具名、耗时、是否成功，不含参数内容中的敏感值） |

---

## 六、Guard（guard.py）

按顺序四道检查，任一不过即抛 `ToolDenied`，由引擎转成结构化错误回给模型：

1. **身份**：`user.role == "admin"`（身份只来自服务端认证上下文，工具参数中不存在 `user_id`）
2. **注册表**：工具名必须命中 Registry
3. **白名单**：必须在 `registry.enabled()` 内
4. **阶段**：写工具需 `AGENT_ALLOW_WRITE` 开启

---

## 七、Context（context.py）

**职责**：构造发给模型的消息数组。

- **系统提示**：注入当前时间、可用工具清单、硬规则（不得编造、只读边界、工具结果优先于记忆）；
- **历史裁剪**：最多 20 条（`MAX_HISTORY`）+ 正文合计 24000 字符（`MAX_TOTAL_CHARS`），从最近往前取，避免长对话撑爆上下文；
- 只取 `user` / `assistant` 两种角色（`ai_messages` 的 CHECK 约束也只允许这两种）。

---

## 八、SSE 协议（router.py + engine.sse）

| 事件 | 载荷 | 前端处理 |
|---|---|---|
| 首帧 | `{"ok":true,"conversation_id":N}` | 建立会话关联 |
| 文本 | `{"delta":"…"}` | 追加到当前气泡（**与旧版完全一致**） |
| 工具开始 | `{"type":"tool_call","id","name","args"}` | 渲染"调用中"胶囊 |
| 工具结束 | `{"type":"tool_result","id","ok","duration_ms","preview"}` | 更新为"完成/失败 · 耗时" |
| 待确认 | `{"type":"action_required","action_id","tool","message","expires_in"}` | 渲染确认卡（P1 写工具） |
| 提示 | `{"type":"notice","text","reason"}` | 灰色提示（轮次上限 / 截断 / 解析异常） |
| 错误 | `{"type":"error","kind","message"}` | 红色错误块，**不落库** |
| 结束 | `data: [DONE]` | 正常收尾标记（错误路径也会发） |

`kind` 取值：`config`（未配置）/ `network`（连不上/超时）/ `auth`（401/403）/ `upstream`（其他 HTTP 错误或响应格式不符）/ `model`（404，模型或路径不对）。

**向后兼容**：旧前端只判断 `evt.delta`，新增事件会被静默忽略；因此新旧前端可共存。

---

## 九、业务 Service（分层与复用）

```
router.py（HTTP：鉴权、限流、参数模型）
    └── service.py（纯数据函数：可被 HTTP 与 Agent 工具同时调用）
            └── db.conn()（SQLite 三库，WAL + ATTACH）
```

| Service | 供哪些工具使用 | 是否与 Request 耦合 |
|---|---|---|
| `workspace/service.py` | `list_todos` | 否（显式收 `user`/`ip` 仅用于审计） |
| `space/service.py` | `search_space`、`list_pomodoro`、`focus_summary` | 否 |
| `projects/service.py` | `list_projects` | 否 |
| `cloud/service.py` | `list_files` | 否 |

**抽取原则**：只抽 P0 需要的读函数，不重构既有业务模块；写函数（创建待办/笔记/番茄钟）同样下沉，供 P1 工具与 HTTP 共用。

---

## 十、数据表

| 表 | 用途 | 备注 |
|---|---|---|
| `ai_conversations` | 会话 | 单用户体系，无 `user_id` |
| `ai_messages` | 消息 | `role` CHECK 仅 `user`/`assistant`，**未改约束** |
| `ai_tool_calls` | 工具调用轨迹 + 待确认动作 | 独立表，避免改 CHECK；含幂等键唯一索引 |

---

## 十一、安全边界（刻意不做的事）

- 模型**不能**执行 SQL / Shell / 任意代码；工具是唯一出口，且必须命中注册表
- 模型**不能**指定身份；`user_id` 只来自认证上下文
- 文件类工具**只给元信息**，不提供下载地址或磁盘路径
- 写操作**必须**由用户在界面点击确认（P1），且默认关闭
- 密钥不出现在日志、审计、SSE、接口响应中
