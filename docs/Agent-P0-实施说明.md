# Agent P0 实施说明（只读工具）

**版本**：v4.4.4 → P0（未改版本号，待 P1 完成后统一升到 4.5）
**完成时间**：2026-11-30
**范围**：5 个只读工具 + Agent 循环 + SSE 协议扩展；**零数据库变更、零写入能力**

---

## 一、这版能做什么

在 AI 对话里问个人数据类问题，模型会**真的去查库**，再基于结果回答：

| 工具 | 能力 | 对应接口 |
|---|---|---|
| `search_space` | 跨库聚合搜索（文章/笔记/项目/文件/音乐/待办） | `GET /api/space/search` |
| `list_todos` | 待办列表（可按完成状态筛选） | `GET /api/workspace/todos` |
| `list_projects` | 项目列表 + 状态 + 进度 | `GET /api/admin/projects` |
| `list_pomodoro` | 专注记录 + 今日完成数 | `GET /api/space/pomodoro` |
| `list_files` | 网盘文件元信息（不含内容） | `GET /api/cloud/files` |

**不能做**（刻意限制）：创建/修改/删除任何数据、上传下载文件、访问服务器文件系统、发起任意网络请求。

---

## 二、启停方式

```bash
# .env 里配置任一 OpenAI 兼容上游
AI_API_KEY=sk-xxx
AI_BASE_URL=https://api.deepseek.com/v1   # 或 OpenAI / 通义 / 本地 vLLM
AI_MODEL=deepseek-chat

# 关闭 Agent（退化为原来的纯文本聊天）
AGENT_ENABLED=0
```

其余可调项（`app/core/config.py`）：`AGENT_MAX_ROUNDS=4`（工具轮次）、`AGENT_MAX_TOOL_CALLS=6`（单请求工具总数）、`AGENT_TOOL_TIMEOUT=5`（单工具超时秒）。

---

## 三、代码结构

```
app/modules/ai/
├── router.py       # /chat 在 Agent 开启时委托 engine；关闭时走原 _upstream_stream
├── engine.py       # 工具调用循环 + SSE 事件编排（约 190 行）
├── context.py      # 系统提示（时间/工具清单/硬规则）+ 历史双上限裁剪
├── guard.py        # 四层闸门：身份 / 白名单 / 阶段 / 参数
└── tools/
    ├── registry.py # ToolSpec + Registry（JSON Schema 由 Pydantic 自动生成）
    ├── executor.py # 超时执行、异常归一、结果裁剪（10 条 / 2000 字符）、审计
    └── impl_read.py# 5 个只读工具实现

app/modules/{workspace,projects,space,cloud}/service.py   # 新增：只读服务层
app/modules/{workspace,projects,space,cloud}/router.py    # 改为薄壳调用 service
```

**为什么先抽 service**：工具需要一个不带 `Request` 依赖的调用入口。原逻辑内联在路由函数里，直接调用会带来 `client_ip`/审计参数耦合。现在 HTTP 与工具共用同一条查询路径，不存在第二份 SQL。

---

## 四、SSE 协议（向后兼容）

```jsonc
data: {"ok": true, "conversation_id": 2}                        // 首帧，与旧版一致
data: {"type": "tool_call", "id": "...", "name": "list_todos", "args": {...}}
data: {"type": "tool_result", "id": "...", "name": "...", "ok": true, "duration_ms": 10, "preview": "..."}
data: {"type": "notice", "text": "..."}                         // 轮次/配额提示
data: {"delta": "文本增量"}                                      // 与旧版完全一致
data: [DONE]
```

旧前端只判断 `evt.delta`，遇到新事件会静默忽略 —— 因此**新旧前端可共存**。

---

## 五、验证记录（2026-11-30）

用独立数据目录 + mock 上游（`C:/tmp/mock_upstream.py`，arguments 故意拆两片下发）实测：

| 用例 | 结果 |
|---|---|
| 单工具问答 | ✅ 参数分片正确合并为 `{"limit":3,"done":-1}`；工具返回 3 条真实待办；模型第二轮基于结果作答"共 3 条记录" |
| 非法参数 `limit=999` | ✅ 返回「参数校验失败」+ 字段明细，不抛异常 |
| 未注册工具 `delete_everything` | ✅ 拒绝：「工具未注册」 |
| 非管理员身份 | ✅ 拒绝：「当前身份无权调用系统工具」 |
| 模型无限调用工具（死循环） | ✅ 3 次执行后第 4 轮拒绝执行 → notice → 正常收尾，无挂起 |
| 聚合搜索 | ✅ 命中待办并保留 content 字段 |
| 无 AI 密钥 | ✅ 503 提示不变（与改造前一致） |
| 服务层抽取回归 | ✅ notes/todos/bookmarks/search/pomodoro/cloud/projects/articles 全部 200 |
| 前端构建 | ✅ `npm run build` 通过，产物 470KB |

**未验证**：真实模型（本地无密钥）、真实浏览器交互（仅接口层验证）、多 provider 差异。

---

## 六、已知限制（P1 待办）

1. 工具调用不落库：`ai_messages` 仍只有 user/assistant 两种角色，工具轨迹仅存在于当次 SSE 流，刷新后消失 → P1 建 `ai_tool_calls` 表
2. 无写入能力：所有写工具要等两阶段确认流落地
3. 无幂等：写入前不涉及，P1 必须补
4. 上下文压缩未做：长对话仍按条数+字符双上限硬切，未做摘要
5. 上游错误仍以文本形式混入回答（沿袭旧行为），P1 改为独立 error 事件
