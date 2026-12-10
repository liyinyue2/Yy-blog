# Y's Space · v5.1.0-glass

个人博客与个人数字空间合一的单站：公开面只负责展示，`/space` 负责使用与管理。
后端 FastAPI 模块化单体 + SQLite；前端 Vue 3 + Vite，无 UI 库，玻璃材质自绘。

> 完整功能盘点见 [`docs/当前版本功能清单.md`](docs/当前版本功能清单.md)（含页面、面板、AI 工具矩阵、数据表、未实装分区）。

## v4 主要变化

- **前后台合成一套产物**：删除 v2 静态多页与根目录 `public/`，`/` 由 SPA 构建产物接管；
  生产 nginx 直接挂 `frontend/dist`。
- **新增资源库** `/library`：`content/resources.json` + 只读接口 `GET /api/public/resources`，
  支持分类筛选与搜索，改 JSON 即生效。
- **首页收为单屏落地页**：只保留 Hero（标题 / 副题 / 阅读入口 / 社交 / 数字空间入口 / 可拖拽玻璃透镜）。
- **公开项目页下线**：导航第三项改为「资源库」；后台「项目」面板保留（管数据）。
- **全站玻璃控件层**：按钮 / 标签 / 分段项统一半透明玻璃 + 外描边；选中球用一个元素在容器内弹性平移。
- **站点设置清理**：移除已无承载位置的公告 / 精选 / 头像 / 简介字段，表单显示前台实际生效的兜底文案。

## 技术栈

| 层 | 选型 |
|---|---|
| 后端 | Python 3.12 · FastAPI · SQLite（blog / music / workspace 三库，WAL + ATTACH） |
| 鉴权 | JWT 双令牌（access 15min / refresh 7d，`typ` 校验）· bcrypt · 登录失败限流 · 审计日志 |
| 前端 | Vue 3.5 · vue-router 4（history 路由）· Vite · 原生 CSS |
| 视觉 | iOS 26 Liquid Glass：Canvas SDF 折射贴图 + SVG feDisplacementMap + `backdrop-filter`；CSS rim light；`cubic-bezier(.3,1.42,.42,1)` 弹性 |

## 目录

```
app/
  core/       配置 / 数据库 / 安全 / 清洗 / 限流 / 审计
  modules/    auth blog tags workspace music cloud projects space ai audit resources links pages plans
  scripts/    启动时自愈迁移（migrate_v2.py）
content/      静态内容源（resources.json）
deploy/       Dockerfile（后端）· nginx.conf（SPA + /api 反代）
frontend/     Vue 源码（src/）与构建产物（dist/，不入库）
docs/         架构、AI 接入、工具与测试文档（见下方「文档索引」）
docker-compose.yml
```

## 文档索引

**AI 能力（推荐按此顺序读）**

| 文档 | 内容 |
|---|---|
| [`docs/AI系统架构.md`](docs/AI系统架构.md) | 配置中心 / Agent Engine / Registry / Executor / Guard / Context / SSE / Service 的分层与边界 |
| [`docs/AI模型接入指南.md`](docs/AI模型接入指南.md) | 怎么配地址、定模型、测连接/对话/工具调用、保存启用、切换模型、错误速查 |
| [`docs/AI工具说明.md`](docs/AI工具说明.md) | 只读工具：名称、功能、参数、返回结构、对应 Service、限制（含分页信封） |
| [`docs/P2.4-计划持久化与进度跟踪.md`](docs/P2.4-计划持久化与进度跟踪.md) | 阶段表设计、回填迁移、进度计算口径、计划详情页与 3 个计划工具 |
| [`docs/测试报告.md`](docs/测试报告.md) | 单元 / API / Mock / 冒烟 / 构建 / 浏览器 / 真实模型 七类测试的区分与结果 |

**其他**

- [`docs/网站全景说明.md`](docs/网站全景说明.md) — 全站页面与后台面板清单
- [`docs/审计报告-2026-11-30.md`](docs/审计报告-2026-11-30.md) — v4.4.4 审计与风险清单
- [`docs/P0.5-阶段七-真实模型接入准备.md`](docs/P0.5-阶段七-真实模型接入准备.md) — vLLM / SGLang / Ollama 接入细节与 Docker 注意事项

## 本地运行

```bash
# 1. 后端
python -m venv .venv && . .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env                               # 填 JWT_SECRET / ADMIN_PASSWORD
python -m app.scripts.init_admin                   # 首次建管理员（不建号则登录全 401）
uvicorn app.main:app --host 0.0.0.0 --port 3002   # 默认监听全部网卡，局域网可访问；仅本机用 --host 127.0.0.1

# 2. 前端（两种方式任选）
cd frontend
npm install
npm run dev        # 开发服务器 http://localhost:8080（热更新）
npm run build      # 构建到 frontend/dist，3002 会直接托管这份产物
```

- `3002` 是应用端口：`/api/*` 走后端，`/` 与页面型深链回落到 `frontend/dist/index.html`。
- `8080` 是 Vite 开发端口：源码热更新；接口默认同源，需要时改 `frontend/vite.config.js` 的代理。
- Windows 上 5141–5240 是系统保留端口段，不要用 5173/5174。

## 生产部署

```bash
cd frontend && npm ci && npm run build && cd ..
docker compose up -d --build
```

compose 会把 `frontend/dist` 挂给 nginx（站点根）、`.env` 喂给后端；`data/ uploads/ logs/` 走卷。
nginx 已配 SPA 回落（`try_files $uri $uri/ /index.html`）与 CSP（`img-src 'self' data: blob:` 是折射贴图所需）。
`content/resources.json`（资源库数据源）已随镜像打包（Dockerfile `COPY content/`），改完内容需重建镜像。

首次部署后需建管理员账号：

```bash
docker compose exec app python -m app.scripts.init_admin
```

## 数据与备份

- `data/` 运行时生成三库与 WAL，`uploads/` 存媒体，`logs/` 存运行日志，`backups/` 存备份——都不入库。
- 表结构变更走启动自愈迁移（`app/scripts/migrate_v2.py`），幂等，可重复执行。

## 已知边界

- 仍是「规划中」的分区：页面管理、友链管理、媒体资源、学习记录、日程、智能体、工作流
  （缺对应数据表与接口，需先做 schema 与迁移）。
- 已实装的空间分区：工作台、云文件、知识库、待办、番茄钟、项目中心、个人资料、账号与安全、
  界面设置、书签、AI 对话、AI 模型配置、系统状态，以及网站管理的 13 个面板（项目面板内含计划详情）；
  P2.5 增加 AI 执行过程可视化、周报复盘、个人知识关联三个面板。
- AI 能力：真实模型接入、Function Calling（注册 21 个工具，`.env` 白名单当前暴露 18 个）、
  写入前用户确认、结构化计划生成、分阶段计划持久化与进度跟踪（`workspace.plan_phases`）。
  新增工具必须同步写进 `AGENT_TOOL_ALLOWLIST`，否则模型看不到也执行不了。
- AI 对话需要服务端配置 `AI_BASE_URL / AI_MODEL`（本地推理服务 `AI_API_KEY` 可留空），
  未配置时页面会明确提示；DB 内配置优先于 `.env`，`.env` 改动需重启实例；
  写入能力由 `AGENT_ALLOW_WRITE` 与 `AGENT_TOOL_ALLOWLIST` 控制。
- 审计留痕：`ai_tool_calls.result_json` 只存前 400 字符预览供列表使用；
  完整返回存 `result_full`，仅单条查询 `GET /api/space/ai/actions/{id}` 返回。
- 数据约束：`todos.priority` 由 workspace 库的两个 BEFORE 触发器约束为 0/1/2
  （SQLite 无法对已有表 ADD CHECK）；迁移幂等且只拦新写入，历史非法值不会被自动改写。
- 删除项目：阶段随项目删除，待办保留并仅把 `phase_id` 回填 0；
  `todos.project_id`、`pomodoro_sessions.project_id`、`plan_adjustments`、`plan_alerts`
  仍可能留下对已删项目的逻辑引用，尚无级联清理。
- 列表工具 `list_todos / list_projects / list_files / list_pomodoro` 支持 `after_id` 游标
  （配 `next_cursor` 翻页，并发写入下不重复）；`offset` 保留兼容。游标模式按 `id` 倒序，
  与 offset 模式的排序口径不同，同一轮遍历不要混用。
- 音乐中心：公开页只做展示与播放；歌单在「网站管理 → 歌单」里维护，数据存 `music.db`，对所有访客一致。
- 单管理员；文章与留言列表未分页；文章编辑器是 HTML 文本 + 预览，不是所见即所得。
- 计划详情页仍只读，勾选任务需到待办页；阶段批量调期无入口，只能逐条 `update_todo`。
- Docker 镜像实际构建未验证；玻璃效果仅在同一浏览器人工复验过。
- 资源库内容为示例条目，替换 `content/resources.json` 即可。

## 版本

当前 `5.1.0-glass`（见 `VERSION` 与 `CHANGELOG.md`）：S3 功能完善七增量（友链/页面/日程/媒体库/学习记录/计划操作/角色/工作流）+ 液态玻璃 UI 多轮收敛 + 三轮视觉审计修复 + Docker/多浏览器复验。
