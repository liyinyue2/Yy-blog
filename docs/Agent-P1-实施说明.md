# Agent P1 实施说明（写入工具 + 两阶段确认）

**基线**：v4.4.4 + Agent P0　**完成时间**：2026-11-30
**核心变化**：写工具具备真实写入能力，但**模型不能直接落库**——必须由用户点击确认后执行。

---

## 一、能力变化

| 工具 | 类型 | 行为 |
|---|---|---|
| `create_todo` | 写 | 生成待确认动作，确认后创建待办 |
| `update_todo` | 写 | 只改传入字段，其余保持原值；确认后更新 |
| `create_note` | 写 | 确认后写入（正文过 `sanitize_html`） |
| `log_pomodoro` | 写 | 确认后记录一次专注 |

只读工具（5 个）行为不变，但**现在都会留痕**到 `ai_tool_calls`（status=done，requires_confirmation=0）。

工具总数：**9 个**（5 只读 + 4 写入）。

---

## 二、两阶段确认流程

```
用户："帮我写个待办"
  → 模型返回 tool_calls: create_todo
  → 引擎判定 readonly=False
  → 写 ai_tool_calls(status=pending)，**不执行**
  → SSE: {"type":"action_required","action_id":7,"message":"将创建待办：..."}
  → 流结束（模型不再作答）

前端渲染确认卡：
  [确认执行] [取消]
        │
        ├─ POST /api/space/ai/actions/7/confirm
        │     → 原子抢锁 UPDATE ... WHERE status='pending'
        │     → 执行工具（真实写库）
        │     → 回写 result / duration_ms / status=done
        └─ POST /api/space/ai/actions/7/cancel → status=cancelled
```

**关键设计取舍**：确认后不再自动触发一次模型对话（避免确认端点变成第二个流式接口）。因此助手在确认前说的话负责"告知将要做什么"，确认后由卡片显示执行结果。模型侧不会复述"已完成"——这是刻意的一致性选择，不是遗漏。

---

## 三、数据库

新增表（幂等迁移 `_ensure_ai_agent_schema`，随启动执行）：

```sql
CREATE TABLE ai_tool_calls (
  id, conversation_id, tool_call_id, tool_name,
  args_json, result_json,
  status,               -- pending|executing|done|failed|cancelled|expired
  requires_confirmation, idempotency_key, duration_ms, error,
  user_id, created_at, executed_at
);
CREATE UNIQUE INDEX idx_ai_tool_idem ON ai_tool_calls(idempotency_key);
CREATE INDEX idx_ai_tool_conv ON ai_tool_calls(conversation_id, id DESC);
```

**没有**改 `ai_messages` 的 `role` CHECK 约束（SQLite 改 CHECK 需 12 步重建表）。工具轨迹独立成表，刷新页面后可通过 `GET /api/space/ai/conversations/{cid}/tools` 回看。

---

## 四、防重放三层

| 层 | 机制 | 效果 |
|---|---|---|
| 插入 | `idempotency_key = sha256(会话+调用id+工具+参数)` 唯一索引 | 同一调用重复登记只产生一条记录 |
| 执行 | `UPDATE ... SET status='executing' WHERE status='pending'` 原子抢锁 | 并发确认只有一个成功 |
| 复查 | 已完成/已取消/已过期直接返回状态，不再执行 | 连点、重试都不会二次写库 |

---

## 五、实测记录（2026-11-30，mock 上游 + 独立数据目录）

| 用例 | 结果 |
|---|---|
| 触发写工具 | ✅ 返回 `action_required`，**待办数未变**，动作 status=pending |
| 首次确认 | ✅ 执行成功，待办落库（id=4，due/priority 正确），动作 status=done |
| 重复确认 | ✅ `duplicate:true`，未产生第二条待办 |
| 真并发确认（同时两个请求） | ✅ 一个 `duplicate:false`、一个 `duplicate:true`，**只写入 1 条** |
| 取消 | ✅ status=cancelled；取消后再确认 → **410** |
| 过期（伪造 created_at 早 10 分钟） | ✅ **410「动作已过期」** |
| 只读工具留痕 | ✅ status=done、requires_confirmation=0 |
| 执行轨迹接口 | ✅ 返回 5 条记录，字段完整 |
| XSS 写入 | ✅ `<script>` 剥离、`onclick` 清除、`javascript:` href 清除 |
| 原写接口回归 | ✅ POST todos/notes/bookmarks/pomodoro、PUT todo 全部 200 |

---

## 六、新增/修改文件

**新增**：`app/modules/ai/actions.py`、`app/modules/ai/tools/impl_write.py`、本文件
**修改**：`ai/engine.py`（写工具分流 + 确认文案）、`ai/guard.py`（放行写工具但要求确认）、`ai/router.py`（confirm/cancel/tools 三个端点）、`ai/tools/__init__.py`（按开关注册写工具）、`ai/tools/executor.py`（ValueError 人话直传）、`core/config.py`（AGENT_ALLOW_WRITE / AGENT_ACTION_TTL）、`scripts/migrate_v2.py`、`workspace/service.py` + `space/service.py`（写函数）、`workspace/router.py` + `space/router.py`（写路径改调 service）、`SpaceAiChat.vue`（确认卡）

---

## 七、已知限制

1. 确认后不会自动续接模型对话（见 §二 取舍说明）
2. 删除类工具未开放（不可逆操作暂不交给模型）
3. 上下文压缩仍未做
4. 真实模型未测（本地无密钥），仅验证了协议与执行链路
