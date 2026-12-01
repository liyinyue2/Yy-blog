# AI Agent 工具说明

> 当前对外暴露 **5 个只读工具**。所有工具仅管理员可用，由模型自主决定是否调用；
> 工具参数由 Pydantic 校验，结果经 Executor 裁剪（列表 ≤10 条 / 文本 ≤2000 字）。

---

## 总览

| 工具 | 一句话 | 数据来源 | 是否对外暴露 |
|---|---|---|---|
| `search_space` | 跨全部内容聚合搜索 | `space_service.search` | ✅ |
| `list_todos` | 查待办 | `workspace_service.list_todos` | ✅ |
| `list_projects` | 查项目 | `project_service.list_projects` | ✅ |
| `list_pomodoro` | 查专注记录 | `space_service.list_pomodoro` | ✅ |
| `list_files` | 查网盘文件元信息 | `cloud_service.list_files` | ✅ |
| `focus_summary` | 按项目聚合专注时长 | `space_service.focus_summary` | ❌ 已实现但不在白名单 |

> `focus_summary` 是后续新增的只读工具，未纳入当前白名单（`AGENT_TOOL_ALLOWLIST` 只列 5 个），因此模型看不到它。

---

## 1. search_space

**功能**：一次查询覆盖文章、笔记、项目、文件、音乐、待办六类内容。适合"有没有关于 X 的东西"这类问题。

| 参数 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `q` | string | 是 | 关键词，1–80 字 |

**返回**

```json
{
  "q": "Agent",
  "hit": 3,
  "groups": [
    {"type": "article", "label": "文章", "count": 1,
     "items": [{"title": "...", "kind": "article", "url": "/post/<slug>"}]},
    {"type": "note", "label": "笔记", "count": 1,
     "items": [{"id": 3, "title": "...", "excerpt": "正文前 120 字"}]},
    {"type": "todo", "label": "待办", "count": 1,
     "items": [{"id": 7, "content": "...", "done": false, "due": "2026-12-01"}]}
  ],
  "degraded": [{"group": "音乐", "error": "OperationalError: ..."}]
}
```

- 每类最多 6 条；`degraded` 仅在**某类查询失败**时出现，如实告知"这类没查到"而不是"没有"
- 各类独立 `try`，单表异常不会让整个搜索失败

**业务 Service**：`app/modules/space/service.py::search`

---

## 2. list_todos

**功能**：查待办清单，可按完成状态与所属项目筛选。适合"我还有什么事没做"。

| 参数 | 类型 | 默认 | 说明 |
|---|---|---|---|
| `limit` | int | 20 | 1–50 |
| `done` | int | -1 | -1 全部 / 0 未完成 / 1 已完成 |
| `project_id` | int | -1 | -1 全部 / 0 未归属项目 / >0 指定项目 |

**返回**

```json
{"total": 12, "returned": 3,
 "items": [{"id": 7, "content": "...", "done": false,
            "due": "2026-12-01", "priority": 2, "project": "Y's Space"}]}
```

- `total` 是满足条件的全量条数，`returned` 是本次实际返回数
- `due` 为空时是**空字符串**（不是 null）

**业务 Service**：`app/modules/workspace/service.py::list_todos`

---

## 3. list_projects

**功能**：查项目列表、状态与完成进度。适合"我手上有哪些项目""X 做到哪了"。

| 参数 | 类型 | 默认 | 说明 |
|---|---|---|---|
| `visibility` | string | ""（全部） | `public` / `private` |

**返回**

```json
{"total": 2,
 "items": [{"id": 1, "slug": "ys-space", "name": "Y's Space",
            "status": "building", "progress": 60,
            "tech": ["Vue", "FastAPI"], "summary": "摘要前 120 字"}]}
```

- `status` 取值受 CHECK 约束：`idea` / `building` / `maintained` / `archived`
- `tech` 已从 JSON 字符串解析为数组，最多 8 项

**业务 Service**：`app/modules/projects/service.py::list_projects`

---

## 4. list_pomodoro

**功能**：查专注记录与今日完成次数。适合"我今天专注了多久""最近的专注记录"。

| 参数 | 类型 | 默认 | 说明 |
|---|---|---|---|
| `limit` | int | 20 | 1–50 |
| `project_id` | int | -1 | -1 全部 / >0 指定项目 |

**返回**

```json
{"total": 40, "today_completed": 3, "returned": 5, "returned_minutes": 115,
 "items": [{"id": 88, "label": "写文档", "minutes": 25, "completed": true,
            "started_at": "2026-11-30 09:00:00", "todo": "关联的待办", "project": ""}]}
```

- `today_completed`：今天已完成的番茄数
- `returned_minutes`：本次返回记录的时长合计（便于直接回答"这几次一共多久"）

**业务 Service**：`app/modules/space/service.py::list_pomodoro`

---

## 5. list_files

**功能**：查私人网盘的文件**元信息**。用于"我有哪些文件""有没有 XX 那份"。

| 参数 | 类型 | 默认 | 说明 |
|---|---|---|---|
| `q` | string | "" | 文件名关键词（模糊匹配） |
| `limit` | int | 20 | 1–50 |

**返回**

```json
{"returned": 2,
 "items": [{"id": 5, "name": "季度报告.pdf", "size": 2048,
            "type": "application/pdf", "starred": false,
            "created_at": "2026-11-02 09:00:00"}]}
```

**安全边界（重要）**

- **只返回元信息**：不提供下载地址、不返回存储路径（SQL 层就不选 `uuid_name`）
- 模型无权据此读取文件内容

**业务 Service**：`app/modules/cloud/service.py::list_files`

---

## 附：未对外暴露的 focus_summary

| 项 | 内容 |
|---|---|
| 参数 | `days`（1–60，默认 7） |
| 返回 | `{days, today_minutes, today_sessions, by_project[], by_day[]}` |
| 用途 | 按项目聚合专注时长，回答"这周时间花在哪" |
| 状态 | 代码已注册，但不在 `AGENT_TOOL_ALLOWLIST`，模型看不到 |

---

## 调用与限制

| 限制 | 值 | 说明 |
|---|---|---|
| 单请求工具调用总数 | 6 | `AGENT_MAX_TOOL_CALLS` |
| 单工具执行超时 | 5 秒 | `AGENT_TOOL_TIMEOUT` |
| 结果裁剪 | 列表 10 条 / 文本 2000 字 | 超出会附 `note` 说明总数 |
| 白名单 | 5 个只读工具 | 修改需改 `.env` 并重启 |

**所有工具的共同约束**：不接收 `user_id`（身份只来自服务端认证）、不执行 SQL/Shell、不写数据。

---

## 工具行为测试覆盖

`tests/test_tools.py`（23 项）逐工具验证：真实数据、状态筛选、空数据、字段完整性、数量上限、缺字段提示、文件不含路径、搜索六类聚合与单类降级。
