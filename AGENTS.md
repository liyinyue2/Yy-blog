# AGENTS.md — 给接手 Agent 的入口契约

> 任何 AI Agent（WorkBuddy / Claude Code / Codex / Cursor 等）在改动本项目前，**必须先读完本文件**。
> 项目根目录：`G:\Yy-blog`，远端：`github.com/liyinyue2/Yy-blog`，当前分支 `main`，版本 `5.1.0-glass`。
> 最后更新：2026-12-10。

---

## 0. 30 秒建立上下文

个人博客 + 个人数字空间合一的单站。公开面只读展示，`/space` 负责使用与管理。后端 FastAPI 模块化单体 + SQLite 三库；前端 Vue 3 + Vite，玻璃材质自绘，无 UI 库。

**读完这五份，你就具备动手条件：**

| 文档 | 作用 |
|---|---|
| `docs/当前版本功能清单.md` | 全站功能、页面、面板、AI 工具矩阵、数据表、未实装分区 |
| `docs/AI系统架构.md` | AI 分层：配置中心 / Engine / Registry / Executor / Guard / Context / SSE |
| `docs/P2.4-计划持久化与进度跟踪.md` | 最近的架构变更（阶段表、进度口径、回填迁移） |
| 本文件第 6 节 | 已知坑清单，**跳过它大概率会重复别人踩过的错误** |
| `docs/UI-液态玻璃按钮标签规范.md` | /space 按钮与标签组件规范（2026-12-08 固定、12-09 永久保存；新增按钮/标签必须照此） |

---

## 1. 五条铁律（违反即视为破坏性操作）

1. **不碰真实数据**：`data/`（三库 + WAL）、`uploads/`、`logs/`、`backups/` 一律不改不删。任何写操作验证必须用 `DATABASE_DIR=C:/tmp/<任务名>-data` 指向隔离库。
2. **不碰 `.env`**：内含 `JWT_SECRET`、`AI_CONFIG_ENCRYPTION_KEY`、`AI_API_KEY`。改它等于改线上凭据；如任务确需变更，先备份为 `.env.bak.<用途>` 并在报告中注明。
3. **不提交敏感文件**：`.env*`、`data/`、`*.db`、`.venv/`、`node_modules/`、`frontend/dist/`、`.workbuddy/`、`tests/_shots/` 均在 `.gitignore` 中，不要 `git add -f` 绕过。
4. **不动他人工作区**：不要 `git reset --hard`、`git checkout --`、`git clean`。工作区可能同时有其他 Agent 的未提交改动。
5. **不擅自扩展范围**：任务没要求的重构、依赖升级、目录重排、文案改写一律不做。发现顺带问题写进"遗留问题"，不要顺手改。

---

## 2. 运行与验证

```bash
# 推荐：用统一脚本启停（按端口精确归属，不会误杀别人的实例）
./scripts/dev.sh status      # 看端口归属与健康状态
./scripts/dev.sh restart     # 停 + 起，改完代码或跑完迁移后用它
./scripts/dev.sh stop        # 只停属于本端口的 uvicorn

# 手动启动（等同 dev.sh start，但不写 PID、不做归属校验）
.venv/Scripts/python.exe -m uvicorn app.main:app --host 0.0.0.0 --port 3002

# 前端（改完必须重建，3002 直接托管 frontend/dist）
cd frontend && npm run build

# 管理入口
http://<本机局域网IP>:3002/space   admin / admin（已暴露到局域网，上线/共享前必须改密）
```

> `scripts/dev.sh` 的安全规则：只在「该 PID 的命令行确实是 uvicorn 且 `--port` 匹配」时才停止，
> 端口被其他进程占用时直接报错退出（退出码 2），绝不按进程名批量杀。

**端口分配（并行时严格遵守，避免互相抢占）**

| 端口 | 用途 |
|---|---|
| 3002 | 主预览实例，**只允许一个**，由人工验收使用 |
| 3003 | 自动化测试实例（写能力开启） |
| 3004 | 自动化测试实例（写能力关闭，用于 P0 只读断言） |
| 3005+ | 其他并行任务按需自取 |
| 3999 | mock 上游（`tests/mock_upstream.py`） |

**隔离实例的完整启动方式**（照抄，别自己发挥）：

```bash
# 写开启实例（3003）
rm -rf /c/tmp/task-data && mkdir -p /c/tmp/task-data
DATABASE_DIR=C:/tmp/task-data AI_API_KEY=x AI_BASE_URL=http://127.0.0.1:3999/v1 \
AI_MODEL=m AI_RATE_MAX=200 AGENT_ALLOW_WRITE=1 \
AGENT_TOOL_ALLOWLIST=search_space,list_todos,list_projects,list_pomodoro,list_files,get_plan_details,get_plan_progress,get_phase_tasks,create_project,create_todo,create_project_with_todos,create_learning_plan,update_todo \
.venv/Scripts/python.exe -m uvicorn app.main:app --port 3003

# 隔离库必须单独建管理员，否则登录全 401
DATABASE_DIR=C:/tmp/task-data .venv/Scripts/python.exe -m app.scripts.init_admin
```

---

## 3. 测试基线（接手第一步：先确认基线是绿的）

**进程内测试**（不需要起服务，直接跑）：

```bash
for t in test_tools test_p21_plan test_p23_pagination test_p24_plan \
         test_engine_unit test_probe test_upstream_contract test_ai_config; do
  printf "%-24s " "$t"; .venv/Scripts/python.exe tests/$t.py 2>&1 | tail -1
done
```

| 套件 | 断言数 | 覆盖 |
|---|---|---|
| `test_tools.py` | 23 | 工具注册、参数校验、结果结构 |
| `test_p21_plan.py` | 13 | 结构化计划生成 |
| `test_p23_pagination.py` | 37 | 分页信封、计数自洽、字符预算缩量 |
| `test_p24_plan.py` | 45 | 阶段持久化、进度计算、逾期、迁移幂等 |
| `test_engine_unit.py` | 12 | Engine 请求构造、错误分类 |
| `test_probe.py` | 11 | 连接/对话/FC 三项自测 |
| `test_upstream_contract.py` | 9 | 上游协议契约 |
| `test_ai_config.py` | 23 | 配置加解密、动态生效 |

**HTTP 端到端测试**（需先起 mock 上游 + 隔离实例）：

| 套件 | 依赖 | 断言数 |
|---|---|---|
| `agent_p0_test.py http://127.0.0.1:3004` | 只读实例（`AGENT_ALLOW_WRITE=0`） | 16 |
| `p1_write_test.py http://127.0.0.1:3003` | 写开启实例 | 15 |
| `p21_e2e_test.py http://127.0.0.1:3003` | 写开启实例 + `P21_DB_DIR=C:/tmp/task-data` | 22 |
| `test_ai_config_api.py http://127.0.0.1:3003` | 写开启实例 | 20 |
| `smoke_test.py http://127.0.0.1:3003` | 写开启实例 | 17 |

> `agent_p0_test` 断言"写工具对模型不可见"，与写开启实例天然冲突，**必须跑在 3004**。
> 判断结果看最后一行汇总（`通过 N / 失败 0`），不要只看退出码——部分脚本异常也会 exit 0。

---

## 4. 代码地图（改哪里 → 找哪个文件）

```
app/core/          config（Pydantic Settings）· database（三库 ATTACH）· security（JWT/bcrypt）
                   sanitize · ratelimit · audit
app/modules/       15 域，每个域 = router.py（HTTP）+ service.py（纯逻辑）
  ai/              router · engine · context · guard · config_store · config_router
                   actions（确认状态机）· probe（三项自测）
                   tools/ registry · executor · paging · impl_read · impl_write · impl_plan
  plans/           service（进度与建议）· router（4 个端点）
  workspace/       service.list_todos（分页 + 排序）
app/scripts/       migrate_v2（幂等自愈迁移）· init_admin · backfill_plan_phases（dry-run 回填）
frontend/src/
  pages/           公开页 7 个
  space/           SpaceShell（导航）· SpaceDashboard/Todos/Projects/AiChat…
                   priority.js（三级优先级唯一映射）· admin/panels/（后台 13 面板）
  glass/engine.js  Liquid Glass 渲染引擎
```

**三条分层纪律**

1. **工具不直接调 router 函数**：router 带 `Request` 依赖，逻辑一律走 `service.py`。新增 Agent 工具只在该层加函数。
2. **schema 变更只能进 `migrate_v2.py` 的 `_ensure_*`**，必须幂等、可重复执行；不许写一次性 ALTER 脚本。
3. **SSE 协议向后兼容**：`{"delta": ...}` 是旧前端唯一认的事件；新增事件必须带 `type` 字段。

---

## 5. 任务契约模板（派活的人照此填写）

给 Agent 派活时，**至少给全这六项**，缺一项就会产生返工：

```markdown
## 任务：<一句话标题>

### 范围
- 允许修改：<精确到文件或模块>
- 禁止修改：<明确排除，例如「不要动 plans/service.py 的进度算法」>

### 需求
<分点写清，避免形容词；涉及数据口径的必须给公式或示例>

### 验收标准
1. <可观测、可验证的条目，例：GET /api/workspace/todos?project_id=3 返回 16 条>
2. ...

### 测试要求
- 新增/修改的测试放 tests/，命名 test_<阶段>_<主题>.py
- 回归：<列出必须保持通过的套件>
- 必须 npm run build 成功（若动前端）

### 数据安全
- 使用隔离库 DATABASE_DIR=C:/tmp/<任务>-data
- 禁止创建/修改/删除真实数据

### 交付物
- 代码改动清单（文件 + 改了什么）
- 测试结果（通过/失败数）
- docs/<阶段>-<主题>.md 报告
- 遗留问题
```

**反面样例**（真实踩过）：只说"改一下 UI"，结果 Agent 重写了整个布局，三处样式不一致、又返工两轮。需求越具体，返工越少。

---

## 6. 已知坑清单（按踩坑频率排序）

| # | 坑 | 现象 | 正确做法 |
|---|---|---|---|
| 1 | **端口被残留进程占用** | `Errno 10048` 启动失败 | `netstat -ano \| grep :3002` 找 PID → `taskkill //PID <pid> //F`，确认端口释放再启动 |
| 2 | **改了 `.env` 却没生效** | 工具数/配置没变 | `.env` 在进程启动时读取，改完必须重启实例；DB 内的 `ai_*` 配置优先于 env |
| 3 | **allowlist 漏加新工具** | 工具注册了但模型看不见 | 新增工具必须同时改 `AGENT_TOOL_ALLOWLIST`，否则 `registry.names()` 不含它 |
| 4 | **SQLite 索引语法** | `CREATE INDEX ... ON schema.table` 报错 | schema 写在索引名前：`CREATE INDEX IF NOT EXISTS workspace.idx_x ON t(col)` |
| 5 | **工具名被拼成 `list_list_todos`** | 模型多轮累计式重发 | `executor._accumulate()` 已处理，新增解析逻辑不要绕过它 |
| 6 | **结果超长被硬截断成非法 JSON** | 模型报解析失败 | 用 `_shrink_json()` 砍最长列表，保证输出始终是合法 JSON |
| 7 | **只读工具写了 `limit` 却不生效** | 传 50 只回 10 条 | 已移除 `MAX_LIST_ITEMS=10` 硬截断，改为字符预算内整条回收；改这里务必同步 `returned` |
| 8 | **前端改了没生效** | 看到的还是旧界面 | 必须 `npm run build`；浏览器再 Ctrl+F5（产物哈希会变，旧 index.html 会 404） |
| 9 | **测试跑了但连的是真实库** | 断言数对不上、数据被动过 | 检查 `DATABASE_DIR` 是否真的生效（`echo $DATABASE_DIR` / 启动日志） |
| 10 | **P21 测试报缺环境变量** | `p21_e2e_test` 直接失败 | 需额外传 `P21_DB_DIR=C:/tmp/task-data` |
| 11 | **`.venv` / `node_modules` 重建** | 以为换目录要重装 | 随目录移动可直接用，无需重建 |
| 12 | **测试连真实库清空配置** | `test_ai_config.py` 曾未自隔离，连真实库 `reset_to_env()` 删掉 9 条 `ai_*` 配置 | 该测试现已自带 `mkdtemp` 隔离 + `_guard_real_database()`（`DATABASE_DIR` 落在 `data/` 内 exit 2）。**新增任何写库测试必须照抄**，且 `LOG_DIR/UPLOAD_DIR` 也要 `setdefault` 指走，否则审计写回仓库 `logs/audit.log` |
| 13 | **`test_ai_config_api.py` 默认只读** | 不传开关时只跑只读用例，写入用例全部 SKIP | 需 `ALLOW_DESTRUCTIVE=1` 才全跑；指向 3002 会被拒绝（exit 2） |
| 14 | **多 worker 冷启动迁移竞态** | 首建库 + `--workers 2` 容器启动即崩 `duplicate column name` | 已修：migrate_v2.run() 对 duplicate column/locked 退避重试；新增部署勿绕过 run() 直接调内部函数 |

---

## 7. 并行协作规则（多个 Agent 同时干活时）

### 7.1 冲突面在哪

| 共享资源 | 冲突后果 | 规避 |
|---|---|---|
| 同一工作目录的文件 | 互相覆盖、读到半成品 | **一 Agent 一分支**，或串行 |
| `frontend/dist` | 构建互相覆盖，看到的界面不是自己的 | 并行时用 `npx vite build --outDir dist-<name>`，或串行构建 |
| 3002 端口 | 抢占失败 / 杀掉别人的预览 | 测试一律 3003/3004/3005 |
| `data/` 真实库 | 数据污染，不可逆 | 一律 `DATABASE_DIR` 隔离 |
| `.env` | 凭据互相覆盖 | 只读，不写 |
| 后台 uvicorn 进程 | 残留进程占端口，或误杀他人实例 | 任务结束显式 `taskkill` **自己启动的 PID**；停之前先 `netstat -ano \| grep :<port>` 确认该端口确实属于自己。**禁止**按进程名批量杀 `python.exe` |

> 血泪教训：曾有 Agent 清理自己的实例时误杀主预览 3002（PID 11096 消失）。判断"能否停"的依据是**端口归属**，不是"看起来像自己起的"。

### 7.2 两种组织方式

**方案 A：串行（推荐，个人项目默认）**

一个 Agent 做完 → 提交到 `feat/<任务>` 分支 → 人工或主 Agent 合入 `main` → 再开下一个。
优点：零环境成本，冲突只会出现在合并时。缺点：等待时间长。

**方案 B：git worktree 并行（任务真的互不相干时）**

```bash
# 每个 Agent 一个独立工作区，共享同一份 .git
git worktree add ../Yy-blog-wt-p25 -b feat/p25-xxx

# worktree 里没有 .venv / node_modules，需单独准备
cp -r .venv ../Yy-blog-wt-p25/            # Windows 下建议直接复制
cd ../Yy-blog-wt-p25/frontend && npm install
```

优点：物理隔离，不会互相覆盖。缺点：每个 worktree 要一份 `.venv`（约 200MB）和 `node_modules`；端口仍需按 7.1 分配。

**不推荐**：多个 Agent 同时在 `G:\Yy-blog` 同一目录里改不同文件 —— 看似不冲突，实际 `npm run build`、`git add -A`、migrate 脚本都会互相踩。

### 7.3 分支与提交纪律

```
main                 始终可运行（能起 3002、测试基线绿）
feat/<阶段>-<主题>    每个 Agent 一条，例：feat/p25-plan-editing
fix/<问题>           缺陷修复
```

- 提交信息格式：`<类型>: <做了什么>`，正文列要点。参考 `b885a7c`。
- **不要直接 push `main`**：推分支，让主 Agent 合并。
- 提交前必过：进程内测试全绿 + `npm run build` 成功（动了前端的话）+ `git status` 无敏感文件。

---

## 8. 交接产出要求（每个 Agent 收尾时必须做）

1. `docs/<阶段>-<主题>.md`：改了什么、为什么、怎么验证、遗留什么。
2. 若变更了架构/口径/约定，**同步更新** `docs/当前版本功能清单.md` 对应章节。
3. 更新 `.workbuddy/memory/MEMORY.md` 的「当前状态」（**这一条最容易被跳过，导致下个 Agent 读到过期信息**）。
4. 清理副作用：停掉自己起的实例、删临时库、不要留 `dist-*` 垃圾目录。
5. 明确"未完成/未验证"的部分，不要用"应该可以"掩盖。

---

## 9. 当前状态（2026-12-10，v5.1.0-glass）

- **已完成**：v4.4.4 全量审计 → AI P0 → P0.5 → P1 → P2.1 → P2.2 → P2.3 → P2.4 → P2.5（计划动态调整与风险预警）→ P2.6（决策补强：七态调整状态机、AI 分析与规则兜底）→ P3.0（主动陪伴助手）→ /space 液态玻璃 UI 统一（vue-bits GlassSurface，规范见 `docs/UI-液态玻璃按钮标签规范.md`）→ 冗余代码审计清理（`docs/审计-2026-12-09-冗余代码清理.md`）
- **工具矩阵**：注册 18 / 暴露 18（受 `AGENT_TOOL_ALLOWLIST` 控制，`.env.example` 已同步）
- **测试**：进程内 28 套 + HTTP e2e 5 套全绿；`npm run build` 通过
- **git**：`v5.1.0-glass` tag 已推（分支 `feat/ui-liquid-glass-2026-12-09`，含 S3 七增量与玻璃 UI 收敛）；工作区仅剩 `.wb-work/` 残留（未跟踪、不入库）
- **待办（按优先级）**
  1. ~~计划详情页只读，勾选任务需跳待办页；阶段批量调期无入口~~ 2026-12-10 已实装：详情抽屉任务勾选 + 阶段批量调期（见 docs/S3-计划详情操作.md）
  2. ~~Docker 实际构建未验证；多浏览器玻璃效果未复验~~ 2026-12-10 已复验：镜像构建+隔离卷冒烟通过、firefox/webkit 截图一致（见 docs/收尾-Docker构建与多浏览器复验.md）；实测揪出多 worker 冷启动迁移竞态并已修（坑 14）
  3. `frontend/dist` 累积历史 hash 产物未清理；`.wb-work/` 未进 `.gitignore`
  4. `app/main.py` OpenAPI `version="2.0"` 与产品版本线不同步（仅记录，未改）
