# Y's Space 项目技术说明书

> 版本基准：`VERSION` = 4.4.4（迁移脚本注释已推进至 v5.0 / P3.0 阶段）；审查日期 2026-12-01。
> 编写原则：**以代码为准**，README 与历史文档仅作线索；每项功能标注实现状态；重要结论附文件路径与函数名；不输出任何真实密钥。
> 本文为一站式完整说明书，覆盖架构、模块、AI Agent、安全、流程、API、选型、完成度与规划，适合技术评审、答辩与 PPT 素材使用。

---

## 目录

1. [项目摘要](#1-项目摘要)
2. [项目背景与建设目标](#2-项目背景与建设目标)
3. [项目整体介绍](#3-项目整体介绍)
4. [系统功能体系](#4-系统功能体系)
5. [总体技术架构](#5-总体技术架构)
6. [前端技术架构](#6-前端技术架构)
7. [后端技术架构](#7-后端技术架构)
8. [数据库架构](#8-数据库架构)
9. [核心功能模块](#9-核心功能模块)
10. [AI Agent 技术架构](#10-ai-agent-技术架构)
11. [核心业务流程](#11-核心业务流程)
12. [API 接口体系](#12-api-接口体系)
13. [技术选型与设计依据](#13-技术选型与设计依据)
14. [系统安全设计](#14-系统安全设计)
15. [部署架构](#15-部署架构)
16. [项目创新点](#16-项目创新点)
17. [项目核心优势](#17-项目核心优势)
18. [当前完成情况](#18-当前完成情况)
19. [项目存在的问题](#19-项目存在的问题)
20. [后续发展规划](#20-后续发展规划)
21. [项目技术总结](#21-项目技术总结)

---

## 1. 项目摘要

Y's Space 是一个**个人博客与个人数字空间合一的单站系统**：公开面是只读的个人博客（文章、项目墙、音乐、留言），登录后进入 `/space` 数字空间，集成了知识库、私人网盘、待办/番茄钟效率工具、分阶段学习计划管理，以及一套**带工具调用与两阶段写入确认的 AI Agent 系统**和**主动陪伴助手**。

- **技术形态**：FastAPI 模块化单体（后端）+ Vue 3 单页应用（前端）+ SQLite 三库（WAL + ATTACH），无微服务、无独立 AI 进程、无第三方 UI 库。
- **规模**：后端 15 个业务域、147 个 HTTP 端点、31 张数据表、21 个 AI 注册工具（只读 13 / 写入 8）；前端约 70 个 Vue 组件、12 层样式体系。
- **AI 能力**：进程内 Agent 引擎（模型→工具→模型，最多 5 轮 6 次调用）、两阶段写入确认状态机、结构化计划生成、风险预警、周报现算、知识关联、P3.0 主动陪伴助手（事件收件箱 + 记忆确认）。
- **验证状态**：本次审查实际运行 10 套进程内测试全部通过（共 252 项断言，0 失败）；Docker 部署配置完整但未实际构建验证。

**一句话定位**：面向单用户的个人数字生活操作系统，以工程化与安全纪律为核心特征，AI 不是附加聊天框，而是受权限闸门约束、能安全操作本人数据的一等公民。

---

## 2. 项目背景与建设目标

### 2.1 要解决的实际问题

从代码反推项目演进（CHANGELOG 与 docs/ 目录共 40 份阶段报告佐证）：

1. **个人内容出口**：文章/笔记/项目/音乐分散在各平台，需要一个完全自主可控的自托管站点（v1 时代 serve.py 单文件起步）；
2. **个人数据整合**：待办、笔记、网盘、专注记录散落多处，`search_space` 聚合搜索工具（`app/modules/ai/tools/impl_read.py:86-105`）一次性跨六类数据检索，解决"我的东西到底在哪"；
3. **计划执行闭环**：学习计划止步于"列出来"，本项目用 `plan_phases` 阶段表 + 真实待办完成状态计算进度（`app/modules/plans/service.py`）+ 风险预警（`analysis.py`）+ 七态调整提案（`adjust.py`），让"计划→执行→复盘→调整"成为闭环；
4. **AI 可用但不可危险**：通用聊天助手无法安全操作个人数据，本项目用权限闸门 + 两阶段确认 + 审计留痕让 AI 能查、能写、但只能经用户确认后写。

### 2.2 目标用户与使用场景

- **站长本人**（唯一 admin 角色）：日常使用数字空间记录待办/笔记/专注、管理博客内容、与 AI 助手对话和派活；
- **访客**：只读浏览博客、听歌、留言、订阅；无注册体系，全站公开面零写权限；
- **AI Agent 接手场景**：多 Agent 协作开发有完整契约（`AGENTS.md` 五条铁律、端口分配、隔离库规范），这本身也是项目特色（见第 16 节）。

### 2.3 建设目标达成概览

| 目标 | 状态 | 证据 |
|---|---|---|
| 公开博客全功能 | 已实现 | blog/projects/music/pages/links/resources 六域 62 个公开端点 |
| 数字空间效率工具 | 已实现 | workspace/plans/space/reports 四域 |
| AI Agent 安全操作数据 | 已实现 | ai 模块全链路 + tests/ 12+ 套测试 |
| 主动陪伴助手 | 已实现 | assistant 模块 + assistant_* 三表 + 7 个 P3.0 测试套件 |
| 容器化部署 | 部分实现（未验证构建） | deploy/Dockerfile + docker-compose.yml 完整，AGENTS.md 待办 #8 自认未验证 |

---

## 3. 项目整体介绍

### 3.1 系统组成

```
Y's Space
├── 公开博客面（访客，无登录）
│   ├── 文章/笔记浏览、分类、标签、搜索、RSS
│   ├── 项目墙（技术栈、进度、动态日志）
│   ├── 在线音乐播放（Range 流式）
│   ├── 留言板（审核制）与邮件订阅
│   └── 自定义页面、友链、资源库
└── 数字空间 /space（admin 登录）
    ├── 工作台（状态总览/时钟/天气/新闻/快捷入口）
    ├── 网站管理（文章/分类/标签/留言/订阅者/项目/云盘/音乐/站点设置/审计）
    ├── 个人空间（知识库笔记/云文件/项目管理/收藏）
    ├── 效率工具（待办/番茄钟/收藏/计划管理/提醒中心/周报）
    ├── AI 中心（对话/工具调用/模型配置/计划风险/知识关联）
    └── 系统设置（个人资料/账号密码/外观/系统状态）
```

### 3.2 开发阶段与技术特点

项目经历 v1（serve.py 单文件）→ v2（FastAPI 重构）→ v3（Vue SPA history 路由）→ v4.x（数字空间整合 + Liquid Glass 视觉）→ AI P0–P3.0（Agent 能力九个阶段迭代）的完整演进，每阶段有独立实施/验收报告（docs/ 目录）。特点：

- **纪律驱动的工程化**：分层纪律（工具不调 router）、schema 只进幂等迁移、SSE 向后兼容，均成文为铁律（`AGENTS.md`）；
- **安全默认**：写工具默认关闭（`AGENT_ALLOW_WRITE=False`）、写入必确认、密钥不下发前端、CSP 禁内联脚本；
- **测试即验收**：每阶段配套进程内/HTTP E2E 测试套件并留下断言数。

---

## 4. 系统功能体系

### 4.1 功能清单与实现状态

| 功能域 | 功能 | 状态 | 代码证据 |
|---|---|---|---|
| 博客 | 文章 CRUD、Markdown 转换、笔记双形态 | ✅ 已实现 | `blog/router.py:99-158`、`blog/convert.py` |
| 博客 | 分类/标签（多态 taggables） | ✅ 已实现 | `tags/router.py:44-107` |
| 博客 | 留言审核、RSS 订阅、订阅者管理 | ✅ 已实现 | `blog/router.py:159-192` |
| 项目墙 | 项目 CRUD、动态日志、公私可见性 | ✅ 已实现 | `projects/router.py:83-189` |
| 音乐 | 上传（mutagen 读时长）、歌单、收藏、播放历史、Range 流式 | ✅ 已实现 | `music/router.py:135-433` |
| 网盘 | 上传（五层校验）、下载、收藏、删除 | ✅ 已实现 | `cloud/router.py:76-189` |
| 效率 | 待办（优先级/截止/项目归属）、笔记、收藏 | ✅ 已实现 | `workspace/router.py:70-171` |
| 效率 | 番茄钟、专注统计 | ✅ 已实现 | `space/router.py:35-79` |
| 计划 | 阶段持久化、进度现算、风险预警 | ✅ 已实现 | `plans/` 五个文件 + `workspace.plan_phases` |
| 计划 | AI 调整提案（七态状态机） | ✅ 已实现 | `plans/adjust.py:1-40` |
| 报告 | 周报现算 + 快照 UPSERT | ✅ 已实现 | `reports/service.py`、`weekly_reports` 表 |
| 知识 | 关键词共现关联、确认流 | ✅ 已实现 | `knowledge/router.py:41-123`、`note_links` 表 |
| AI | 对话 CRUD、SSE 流式、重新生成、主动消息注入 | ✅ 已实现 | `ai/router.py:94-336` |
| AI | 21 工具矩阵 + 两阶段写入确认 | ✅ 已实现 | `ai/tools/*`、`ai/actions.py` |
| AI | 模型配置中心（DB 优先/env 兜底、密钥加密入库） | ✅ 已实现 | `ai/config_store.py`、`AI_CONFIG_ENCRYPTION_KEY` |
| 助手 | P3.0 主动陪伴（事件/记忆/收件箱/气泡文案） | ✅ 已实现 | `assistant/` 四文件 + `assistant_*` 三表 |
| 空间 | 聚合搜索、天气/新闻代理（wttr.in/RSS，30min 缓存） | ✅ 已实现 | `space/router.py:30,107-175` |
| 系统 | 审计日志查询、健康检查 | ✅ 已实现 | `audit/router.py:12`、`main.py:151-153` |
| 页面管理/友链管理/媒体库/学习记录/日程 | 设计预留 | ⏳ 仅设计 | `router.js:28-49` plan() 占位页注明能力缺口 |
| 智能体/工作流（多 Agent 编排） | 设计预留 | ⏳ 仅设计 | `router.js:54-55` |
| Docker 部署 | 配置完整，构建未验证 | ⚠️ 部分实现 | `deploy/`、AGENTS.md 待办 #8 |

### 4.2 页面体系

- 公开页 8 条路由（`frontend/src/router.js:9-17`）：Home/Articles/Post/Library/Messages/Music/About/404；
- 数字空间 21 条子路由：实装 15 + plan 占位 6（`router.js:19-62`）；
- 后台面板 14 个（`frontend/src/admin/panels/`）：Overview/Articles/Categories/Tags/Messages/Subscribers/Music/MusicPlaylists/Projects/Settings/AiConfig/Audit/Account/PlanDetailDrawer。

---

## 5. 总体技术架构

### 5.1 架构模式判定

**模块化单体（Modular Monolith）+ 单页前端，无微服务、无独立 AI 服务进程。** 判定证据：

- 唯一后端进程入口，18 个业务路由注册于同一 FastAPI 实例（`app/main.py:131-148`）；
- 模块间不通过 HTTP/RPC 调用，直接 import 对方 service 层（`ai/tools/impl_read.py:16-19` 同时依赖四域 service）；
- AI Agent 是进程内编排器（`ai/engine.py`），经 urllib 直连 OpenAI 兼容上游，无队列、无定时任务进程，过期判断全部惰性现算。

### 5.2 系统总体架构图

```mermaid
flowchart TB
    subgraph CLIENT["浏览器"]
        GUEST["公开博客访客（无登录）"]
        ADMIN["站长 /space（JWT 登录）"]
    end
    subgraph EDGE["接入层"]
        NGINX["Nginx（生产）<br/>静态托管 /api 反代 /CSP"]
        UVICORN["FastAPI 应用<br/>app/main.py · 3002(开发)/8000(容器)"]
    end
    subgraph BACKEND["FastAPI 模块化单体（同进程）"]
        JWT["security.py<br/>JWT 双令牌 + RBAC"]
        subgraph PUB["公开面：blog projects music pages links resources"]
            P1["只读 API 62 端点"]
        end
        subgraph PRIV["管理面：workspace plans cloud space reports knowledge audit tags"]
            P2["require_admin 保护"]
        end
        subgraph AIMOD["AI 模块"]
            AIR["router +engine +guard"]
            REG["registry 21 工具"]
            EXE["executor +actions"]
            ANA["analyst 事实解读"]
        end
        subgraph ASST["P3.0 陪伴助手"]
            EVT["events 收件箱"]
            CMP["compose 气泡文案"]
            MEM["memory 确认记忆"]
        end
    end
    UP["OpenAI 兼容上游<br/>/chat/completions stream"]
    EXT["wttr.in / RSS 新闻源"]
    subgraph DATA["data/ uploads/ logs/（卷挂载）"]
        DB1["blog.db 19表"]
        DB2["workspace.db 7表"]
        DB3["music.db 5表"]
        UPF["uploads/ 私有文件"]
        LOGF["logs/audit.log"]
    end
    GUEST --> P1
    ADMIN --> JWT --> P2
    JWT --> AIMOD
    JWT --> ASST
    NGINX --> UVICORN
    UVICORN --> DATA
    AIR --> REG --> EXE --> P2
    ANA --> UP
    AIR --> UP
    CMP --> ANA
    EVT --> P2
    UVICORN -->|"服务端代理+30min缓存"| EXT
```

### 5.3 前后端组织与通信

| 维度 | 实现 | 证据 |
|---|---|---|
| 通信 | REST JSON + SSE 流式聊天 + HTTP Range 音乐 + multipart 上传 | 各 router、`client.js` |
| 开发态 | FastAPI 挂载 `frontend/dist`，`_spa_shell()` 处理 history 深链回退 | `main.py:96-105,165-170` |
| 生产态 | Nginx 托管静态 + `/api/` 反代 app:8000 + 旧 .html 链接 301 | `deploy/nginx.conf` |
| 旧链兼容 | 前端路由守卫映射 8 个 v2 `.html` 地址 | `router.js:81-96` |
| 模块通信 | service 层进程内 import；AI SSE 事件向后兼容（`{"delta"}` 为旧前端唯一识别事件） | `AGENTS.md:139-141` |

---

## 6. 前端技术架构

### 6.1 技术底座（实测 package.json）

| 项 | 版本 | 用途与说明 |
|---|---|---|
| Vue | ^3.5.44 | Composition API + `<script setup>`；无 Pinia/Vuex——状态用模块级单例 + composables（usePlayer/useConfirm/useSettings）+ sessionStorage |
| vue-router | ^4.6.4 | history 模式；嵌套布局（SpaceShell）；meta.plan 承载未实装分区说明 |
| Vite | ^8.3.5 | 构建；产物由 3002/8000/Nginx 三种方式托管 |
| three | ^0.187.0 | 首页视觉场景 |
| 自绘 Liquid Glass | 零依赖 | `glass/engine.js`：Canvas 圆角盒 SDF 位移贴图 → SVG feImage+feDisplacementMap → `backdrop-filter:url(#id)`；算法源自 Aceternity LiquidGlass（MIT，THIRD-PARTY.md 注明） |
| UI 库 | 无 | 12 个样式层文件（tokens/glass/page/admin/space/ai-center/music/space-jelly 等）全自绘 |

### 6.2 路由与权限

- **三级路由**：公开 8 条 / 空间 21 条（含 6 条 plan 占位）/ 旧后台 `/yy-AviuuP3r` 重定向；
- **登录门模式**：前端不做路由强守卫，`SpaceShell.vue:153` 以 `authed = ref(isAuthed())` 原地切换登录门/内容；真正的安全边界在后端 `Depends(require_admin)`，401 由请求层捕获后清令牌回落登录门（`client.js:89-101`）；
- **双令牌自愈**：`api()` 401 → refresh 换新对 → 重试一次 → 失败 `clearTokens()`（`client.js:90-101`）；
- **登录态响应性**：`onAuthChange` 发布-订阅修复"普通变量变化不触发 computed"缺口（`client.js:18-31`）。

### 6.3 视觉体系

- 设计令牌 `tokens.css` + `data-theme="dark"` 暗色主题启动即应用防闪白（`main.js:11-17`）；
- 后台专属果冻层 `space-jelly.css`（作用域 `.space-shell`，最后加载覆盖 scoped 样式），`SpaceShell.vue` 注入共用 SVG filter（lg-edge-sm/md/lg 三档折射），组件经 `backdrop-filter: url(#lg-edge-xxx)` 引用，避免逐实例包装导致 DOM 膨胀；
- AI Orb 三件套（AiOrb/Effects/Face）八态视觉，配套状态机 `assistant/state-machine.js`。

---

## 7. 后端技术架构

### 7.1 分层架构图

```mermaid
flowchart TB
    subgraph L1["接入层 main.py"]
        MW["security_headers 中间件（CSP/HSTS/nosniff/frame-deny）<br/>CORS 白名单 · SPA 回退 · 统一异常处理器"]
        RT["18 个业务 Router + /api/health + /rss.xml"]
    end
    subgraph L2["路由层 modules/*/router.py"]
        DEP["Depends(require_admin) 权限闸<br/>Pydantic Body 校验 · rate_hit 限流埋点 · audit_log 埋点"]
    end
    subgraph L3["服务层 modules/*/service.py"]
        SVC["纯业务逻辑（不持 Request）<br/>同一函数被 HTTP 与 AI 工具复用"]
    end
    subgraph L4["数据层"]
        DBM["database.py：thread-local 连接 · WAL · FK ON · ATTACH"]
        MG["migrate_v2.py：14 个 _ensure_* 幂等自愈"]
    end
    subgraph CORE["横切核心 core/"]
        CFG["config.py pydantic-settings"]
        SEC["security.py JWT/bcrypt/RBAC"]
        RL["ratelimit.py 滑窗限流"]
        SAN["sanitize.py HTML 白名单"]
        AUD["audit.py 行锁追加"]
    end
    MW --> RT --> DEP --> SVC --> DBM --> MG
    DEP -.-> SEC & RL
    SVC -.-> SAN & AUD
```

### 7.2 请求处理流程

1. lifespan 启动：production 校验 `JWT_SECRET≥32` 字符否则拒启（`main.py:38-39`）→ `db.init()` 建三库 WAL → `migrate_v2.run()` 幂等迁移（`main.py:36-47`）；
2. 每请求：CORS → security_headers（6 项响应头，`main.py:67-93`）→ 路由匹配 → 依赖注入鉴权 → Pydantic 校验 → service → SQLite → JSON/SSE 响应；
3. 异常：HTTPException → `{detail, error}`；422 统一格式；开发态 GET 404 无扩展名回落 SPA 外壳（`main.py:108-128`）。

### 7.3 模块依赖要点

- `workspace.service` 是被复用最多的服务层（workspace 路由 / AI 工具 / reports 周报 / assistant 事件四方）；
- AI 工具层单向依赖业务 service，反向无依赖；assistant 单向依赖 ai.analyst；
- 无循环依赖、无内部 HTTP 自调用。

---

## 8. 数据库架构

### 8.1 总体设计

**SQLite 三库 + WAL + ATTACH 跨库**（`app/core/database.py`）：

| 库 | 表数 | 职责 |
|---|---|---|
| blog.db（主库） | 19 | 用户/文章/分类/标签/留言/订阅/设置/文件元数据/项目/番茄钟/AI 对话与工具轨迹/助手三表/周报 |
| workspace.db | 7 | 待办/笔记/收藏/计划阶段/调整提案/风险提醒/知识关联 |
| music.db | 5 | 曲目/歌单/歌单曲目/播放历史/收藏 |

连接管理：每线程一个连接（`threading.local`），建立时执行 `PRAGMA journal_mode=WAL` + `foreign_keys=ON` + `busy_timeout=10000`，并 `ATTACH workspace.db AS workspace`、`music.db AS music`——三库可跨 schema JOIN（如计划进度 join todos）。拆库动机：AI 对话表增长快、效率与音乐数据生命周期不同，独立备份迁移互不影响。

### 8.2 核心表结构（实测 sqlite_master，31 表全量）

**blog.db 关键表**

| 表 | 关键约束/字段 | 用途 |
|---|---|---|
| users | username UNIQUE、role 默认 admin | 单管理员体系 |
| articles | slug UNIQUE、kind CHECK(article/note)、published_at 索引 | 文章+知识库笔记双形态 |
| tags + taggables | UNIQUE(tag_id,entity_type,entity_id)、FK CASCADE | 多态标签（文章/项目/曲目共挂） |
| projects | status CHECK 四态、visibility CHECK 公私 | 项目墙，公私可见性控制 |
| ai_messages | FK→conversations CASCADE、role CHECK(user/assistant)、origin/event_id | 对话 + 主动消息标记 |
| ai_tool_calls | status 六值、requires_confirmation、**idempotency_key UNIQUE（防重放）**、result_json(400 字预览)+result_full(全量) | 工具调用轨迹与两阶段确认载体 |
| assistant_events | dedup_key 部分唯一索引、status/ready_at/not_before | 陪伴助手事件收件箱 |
| assistant_memories | UNIQUE(user_id,kind,content) | 用户**确认过**的记忆（pending 不注入提示词） |
| weekly_reports | UNIQUE(week_start,week_end) | 周报快照 UPSERT |

**workspace.db 关键表**：todos（due/priority/project_id/phase_id/completed_at；priority 由双 BEFORE 触发器强制 0-2）、plan_phases（sort_order/status）、plan_adjustments（七态 status + payload_json._run 记录执行结果）、plan_alerts（dedup_key 部分唯一）、note_links（UNIQUE(note_id,target_type,target_id)）。

**music.db**：tracks（visibility CHECK）、playlist_tracks（复合主键 playlist_id+track_id + position 排序）。

### 8.3 ER 图

```mermaid
erDiagram
    users ||--o{ files : "上传"
    categories ||--o{ articles : "分类 FK"
    tags ||--o{ taggables : "FK CASCADE"
    articles ||--o{ taggables : "entity_type=article"
    projects ||--o{ project_logs : "FK CASCADE"
    projects ||--o{ plan_phases : "逻辑关联"
    plan_phases ||--o{ todos : "phase_id 逻辑"
    projects ||--o{ pomodoro_sessions : "project_id 逻辑"
    ai_conversations ||--o{ ai_messages : "FK CASCADE"
    ai_conversations ||--o{ ai_tool_calls : "轨迹"
    users ||--o{ assistant_events : "user_id"
    users ||--o{ assistant_memories : "user_id"
    users ||--o{ assistant_settings : "PK"
    playlists ||--o{ playlist_tracks : "复合主键"
    tracks ||--o{ playlist_tracks : "position"
    tracks ||--o{ play_history : "播放"
    tracks ||--o{ track_favorites : "收藏"
    notes ||--o{ note_links : "知识关联"
```

**外键事实**：blog 库内 4 处真实 FK；workspace 库 todos.project_id/phase_id、plan_phases.project_id 为**逻辑关联（无物理 FK）**，删除项目不级联清理——这是已知取舍并记录于 AGENTS.md 待办 #5。

### 8.4 迁移与一致性

- `migrate_v2.py`（682 行）**每次启动运行**，14 个 `_ensure_*` 幂等：建表 IF NOT EXISTS、加列先查 PRAGMA、约束用 `CREATE TRIGGER IF NOT EXISTS`（如 P2.5 用双触发器实现 priority CHECK 等价语义，避免 SQLite 重建表 12 步流程与丢数据风险，`migrate_v2.py:521-538`）；
- 事务：service 层显式 `conn.commit()`；工具执行失败 `rollback()` 不留悬挂写锁（`ai/actions.py:121-122`）；
- 备份：`app/scripts/backup.py`；真实库曾按阶段备份至 `data/backup-2026-12-01-p24/`；
- 数据流示例（一条待办）：SpaceTodos.vue → `POST /api/workspace/todos` → Pydantic 校验 → service.create_todo → INSERT workspace.todos（触发器校验）→ commit（WAL）→ 审计留痕。

---

## 9. 核心功能模块

15 个业务域逐一交叉验证（前端页面 × 后端端点 × 数据表）：

| # | 模块 | 定位与主要功能 | 前端 | 后端核心端点 | 数据表 | 状态 |
|---|---|---|---|---|---|---|
| 1 | auth | 登录/刷新/登出/改密，双令牌+失败限流 | SpaceShell 登录门 | /api/auth/* 5 个 | users | ✅ |
| 2 | blog | 文章/笔记/分类/留言/订阅/RSS/站点设置；docx/pdf 一键转 Markdown | SiteManager 6 面板 | /api/articles* 等 28 个 | articles/categories/messages/subscribers/settings | ✅ |
| 3 | tags | 多态标签：创建/指派/按实体反查 | TagsPanel | /api/tags* 5 个 | tags/taggables | ✅ |
| 4 | workspace | 待办（优先级/截止/游标分页）、笔记、收藏 | SpaceTodos/Notes/Bookmarks | /api/workspace/* 11 个 | todos/notes/bookmarks | ✅ |
| 5 | plans | 阶段/进度/风险/分析/建议/七态调整提案 | SpaceProjects+PlanDetailDrawer | /api/plans/* 14 个 | plan_phases/adjustments/alerts | ✅ |
| 6 | music | 上传（mutagen 元数据）、歌单 CRUD、收藏、历史、Range 流式 | MusicView+6 组件 | /api/*music* 17 个 | 5 表 | ✅ |
| 7 | cloud | 私人网盘：五层校验上传/下载/收藏/删除 | SpaceFiles | /api/*cloud* 5 个 | files | ✅ |
| 8 | projects | 项目墙 CRUD+动态日志，公私可见性 | ProjectsPanel/LibraryView | /api/*projects* 10 个 | projects/project_logs | ✅ |
| 9 | space | 聚合搜索、番茄钟、专注统计、天气/新闻代理、网络信息 | SpaceDashboard | /api/space/* 8 个 | pomodoro_sessions | ✅ |
| 10 | ai | 对话 CRUD/SSE 聊天/重新生成/主动注入/动作确认/工具轨迹/AI 配置中心 | SpaceAiChat/AiConfigPanel | /api/space/ai/* 11 个 | ai_* 3 表 | ✅ |
| 11 | assistant | P3.0 主动陪伴：事件收件箱/ack/dismiss/记忆确认/设置 | AssistantBubble/Orb | /api/space/assistant/* 14 个 | assistant_* 3 表 | ✅ |
| 12 | reports | 周报现算（任务/专注/计划表现）+快照 | WeeklyReportPanel | /api/space/reports/* 4 个 | weekly_reports | ✅ |
| 13 | knowledge | 关键词/标签/同项目共现知识关联 + 人工确认流 | KnowledgeLinks(SVG 关联视图) | /api/space/knowledge/* 8 个 | note_links | ✅ |
| 14 | audit | 审计日志分页查询 | AuditPanel | /api/audit 1 个 | logs/audit.log | ✅ |
| 15 | pages/links/resources | 自定义页/友链/资源库（content/resources.json 数据源） | 前台页 | 9 个公开端点 | settings/resources.json | ✅ |

**重点模块详析——计划管理（plans）**：

- **用户流程**：AI 生成结构化计划（create_learning_plan）→ 两阶段确认落库（项目+阶段+待办）→ 工作台看进度 → 提醒中心收风险预警 → AI 提调整提案 → 用户在确认卡批准 → 逐条执行（部分成功不整笔回滚，失败可 retry）；
- **核心逻辑**：进度百分比一律由 `plans/service.py` 从真实待办完成状态现算，模型与前端都不允许估算（系统提示词硬规则 `ai/context.py:83-88`）；
- **关键技术**：七态状态机 `proposed→accepted→executing→succeeded/partial/failed`（旁支 rejected/expired），中间态落库+乐观锁，`payload_json._run` 记录每条执行结果（`adjust.py:1-40`）；
- **状态**：✅ 已实现（P2.1–P2.6 六个阶段迭代，测试 75+49 项全绿）。

---

## 10. AI Agent 技术架构

### 10.1 总体架构与角色分工

AI 不是独立服务，是主进程内的一个模块族，分层职责（全部有代码实证）：

| 层 | 文件 | 职责 |
|---|---|---|
| 配置中心 | `config_store.py` + `config_router.py` | 模型 Base URL/Key/参数存 DB（Fernet 加密密钥，`AI_CONFIG_ENCRYPTION_KEY`），DB 优先 env 兜底，**保存后无需重启即生效**（每次请求重新解析 `engine.py:104-105`） |
| 上下文 | `context.py` | 系统提示词（当前时间/工具清单/反编造硬规则/分页续查规则/风格三档/确认记忆注入）；历史裁剪 20 条 + 24000 字符双上限 |
| 引擎 | `engine.py` | 模型→工具→模型循环（最多 5 轮 6 次调用）；流式分片合并（`_accumulate` 兼容增量/累计/重发三种上游风格）；SSE 事件编排 |
| 闸门 | `guard.py` | 三重检查：身份必须 admin → 工具必须命中 Registry → 写工具需 `AGENT_ALLOW_WRITE` 开启 |
| 注册表 | `tools/registry.py` | **Registry 即白名单**：JSON Schema 由 Pydantic 参数模型自动生成，发给模型的 schema 与执行前 guard 用同一份 enabled 列表 |
| 执行器 | `tools/executor.py` | Pydantic 校验 → 线程池执行（5 秒超时）→ 结果裁剪（3000 字预算内"砍最长列表"保证合法 JSON）→ 审计 |
| 确认状态机 | `actions.py` | 写入两阶段确认：pending→executing→done/failed；幂等键 sha256 防重放；原子抢锁 `UPDATE...WHERE status='pending'` |
| 分析器 | `analyst.py` | 事实→定性解读的窄封装：不算数字/不写库/绝不抛异常/不重试，失败回退规则文案，`source` 字段区分模型与规则 |
| 陪伴助手 | `assistant/` | 事件生成（去重/优先级/勿扰时段）→ 气泡文案（模型或规则，≤80 字）→ 收件箱 → 主动消息注入对话流（幂等） |

### 10.2 工具矩阵（运行时实测：注册 21，只读 13 / 写入 8）

| 只读工具 | 用途 | 写入工具 | 确认后行为 |
|---|---|---|---|
| search_space | 跨六类数据聚合搜索 | create_project | 建项目 |
| list_todos / list_projects / list_pomodoro / list_files | 分页+游标查询 | create_todo | 建待办 |
| focus_summary | 专注时长按项目聚合 | create_project_with_todos | 建项目+挂待办 |
| get_plan_details / get_plan_progress / get_phase_tasks | 计划结构与真实进度 | create_learning_plan | 分阶段学习计划 |
| analyze_plan_gaps / get_plan_risks | 计划缺口与风险（可附 AI 建议） | update_todo | 改待办字段 |
| get_weekly_report | 周报现算数据 | create_note | 建笔记 |
| find_related_knowledge | 相关知识检索 | log_pomodoro | 记专注 |
| | | propose_plan_adjustment | 生成调整提案草稿（不动业务表） |

白名单二次过滤：`.env` 的 `AGENT_TOOL_ALLOWLIST` 默认暴露 18 个（`.env.example:31-33`），Registry.enabled() 同时作用于"发给模型的 schema"与"执行前 guard"两处（`registry.py:54-63`）。

### 10.3 Agent 工作流程图

```mermaid
sequenceDiagram
    participant U as 站长(前端)
    participant R as ai/router.py
    participant E as engine.py Agent循环
    participant G as guard.py
    participant X as executor.py
    participant A as actions.py
    participant M as OpenAI兼容上游
    participant DB as SQLite三库

    U->>R: POST /chat (conversation_id, content) + Bearer
    R->>R: 限流(60s/10次) · 审计埋点 · 落库用户消息
    R->>E: agent_stream(messages, text_sink)
    E->>E: context.build_messages(系统提示+裁剪历史)
    loop 最多5轮（末轮收回工具）
        E->>M: stream chat/completions (+tools schema)
        M-->>E: delta 文本 / tool_calls 分片
        E-->>U: SSE {"delta"} 增量透传
        alt 只读工具
            E->>G: require_tool_access(user,name)
            G-->>E: ToolSpec 放行
            E->>X: execute_tool(校验→5s超时→裁剪)
            X->>DB: service 层查询
            X-->>E: {ok,result≤3000字}
            E->>A: record_read 轨迹留痕
            E-->>U: SSE tool_result
            E->>M: tool 消息回传继续本轮
        else 写入工具
            E->>G: require_tool_access（需 AGENT_ALLOW_WRITE）
            E->>X: Pydantic 参数校验（不执行）
            E->>A: create_pending（幂等键，status=pending）
            E-->>U: SSE action_confirmation_required<br/>(preview_ops 结构化预览)
            U->>R: POST /actions/{id}/confirm 或 /cancel
            R->>A: confirm：原子抢锁→逐条执行→落结果
            A->>DB: 真正写入业务表
            A-->>U: {ok,status,result}
        end
    end
    E-->>U: 结束（文本落库，SSE 关流）
```

### 10.4 AI 与业务系统集成方式

1. **复用 service 层**：工具不复制 SQL，全部走业务模块 service（分层纪律 AGENTS.md #1），HTTP 与 AI 拿到的口径天然一致；
2. **轨迹持久化**：只读调用也留痕 `ai_tool_calls`（预览 400 字 + result_full 全量），审计可回放（`actions.py:100-122`）；
3. **确认卡结构化**：`preview_ops()` 把写入意图转成前端可渲染的操作清单（项目/待办/阶段逐条展示），`write_summary()` 统计口径区分实体与分组字段（`actions.py:125-226`）；
4. **模型不可用即降级**：analyst/compose 绝不抛异常，回退规则文案，`source=model|rule` 让前端如实标注；
5. **反编造纪律**：系统提示词强制"只有工具返回了结果才能陈述数字；进度百分比必须引用工具返回值"（`context.py:76-92`）。

### 10.5 实现状态判定

**已实现且端到端可用**——判定依据：12+ 套测试覆盖引擎单测/工具注册/分页/计划/确认流/上游契约；真实模型验收脚本 `tests/real_model_acceptance.py` 存在且 docs/ 有 P0 真实模型联调报告；本次审查实测 agent_p0 之外的 10 套进程内测试 252 项全绿。**不是普通 API 包装**：具备工具循环、结构化计划生成、两阶段确认、风险预警、主动陪伴等自主链路；但也如实说明：Agent 无长期自主任务执行（无后台守护进程），所有动作由用户消息触发、写入必经人工确认，属于"受控智能体"而非自治 Agent。

---

## 11. 核心业务流程

### 11.1 用户登录与身份验证

```mermaid
sequenceDiagram
    participant FE as 前端(client.js)
    participant B as /api/auth/login
    participant RL as ratelimit
    participant DB as users表

    FE->>B: POST {username,password}
    B->>RL: rate_limited(login-fail:IP, 900s, 5次)
    alt 已锁
        B-->>FE: 429（audit: login-locked）
    else
        B->>DB: SELECT password_hash
        alt bcrypt 校验失败
            B->>RL: rate_hit 记失败（audit: login-fail）
            B-->>FE: 401
        else 成功
            B-->>FE: access(15min) + refresh(7d)（audit: login-ok）
            FE->>FE: setTokens→sessionStorage→notifyAuth
        end
    end
    Note over FE: 后续请求 401 时<br/>POST /refresh 换新对并重试一次
```

要点：失败才计数（成功不占额度）、typ 字段区分 access/refresh（`security.py:52-61`，防 refresh 混用）、生产信任 X-Real-IP 防伪造（`ratelimit.py:43-50`）。

### 11.2 文章发布流程

写文章（write 面板）→ `POST /api/admin/convert`（docx/pdf 经 python-docx/pymupdf 转 Markdown）或直接编辑 → `POST /api/admin/articles` → Pydantic 校验 → `sanitize_html()` 白名单清洗（只放行 17 种标签，a 仅保留 http(s)/相对 href，`sanitize.py:5-8,56-66`）→ 落 articles 表 → 前台 `/post/:slug` 读取 + `POST /articles/{slug}/view` 计数 → RSS 自动可发现。

### 11.3 文件上传流程（网盘，安全最重的一处）

```mermaid
flowchart LR
    A["选择文件"] --> B["扩展名白名单"]
    B --> C["流式写入<br/>512KB分块"]
    C --> D{"20MB 上限"}
    D -->|超限| E["删除落盘文件·400"]
    D -->|通过| F["MIME 魔数签名校验"]
    F --> G{"zip/docx/xlsx/pptx"}
    G -->|"ZIP 中央目录全量预检<br/>解压炸弹防护"| H["UUID 无扩展名落盘"]
    H --> I["files 表登记·审计"]
```

证据 `cloud/router.py:70-133`：文件名清洗、UUID.hex 无扩展名落盘（防被当脚本执行）、签名不符或 ZIP 炸弹即删临时文件，Nginx 不可直达 uploads 目录（`config.py:20`）。

### 11.4 后台管理操作流程

任意管理操作（如删除文章）：前端 SiteManager → api() 带 Bearer → require_admin 依赖校验（401/403 即止）→ service 变更 → `audit_log("article-delete", ...)` 追加 logs/audit.log → AuditPanel 可分页回查。敏感 AI 动作额外走 ai_tool_calls 表六态轨迹。

### 11.5 AI 写入两阶段确认流程

见第 10.3 节时序图右下分支。关键防重放三层（`actions.py:9-13`）：幂等键唯一索引挡重复插入；confirm 原子抢锁 rowcount 判胜者；已完成/取消的动作再确认直接返回现状不重复执行。TTL 默认 300 秒（`AGENT_ACTION_TTL`），过期惰性判断无需后台任务。

---

## 12. API 接口体系

共 **147 个端点**（grep 实测），按域分布与权限：

| 模块 | 端点数 | 权限 | 代表端点 |
|---|---|---|---|
| auth | 5 | login/refresh 公开，me/password/logout 需登录 | POST /api/auth/login、POST /api/auth/refresh |
| blog | 28 | 公开 12（文章/分类/留言提交/订阅/RSS/统计），管理 16（require_admin） | GET /api/articles、POST /api/admin/articles、POST /api/admin/convert |
| tags | 5 | 公开 2，管理 3 | POST /api/admin/tags/assign |
| workspace | 11 | 全部 require_admin | GET/POST/PUT/DELETE /api/workspace/todos、notes、bookmarks |
| plans | 14 | 全部 require_admin | GET /api/plans/{id}/progress、POST .../adjustments、POST .../apply|retry|reject |
| music | 17 | 公开 4（tracks/playlists/now/stream），管理 13 | GET /api/public/music/stream/{tid}（Range）、POST /api/admin/music/upload（110m 通道） |
| cloud | 5 | list/download 公开登录即可读，upload/patch/delete 需 admin | POST /api/admin/cloud/upload |
| projects | 10 | 公开 2+页面路由，管理 8 | GET /api/public/projects/{slug} |
| space | 8 | 全部 require_admin | GET /api/space/search、/weather、/news（外部代理+30min 缓存） |
| ai | 11 | 全部 require_admin | POST /api/space/ai/chat（SSE）、POST /api/space/ai/actions/{id}/confirm |
| assistant | 14 | 全部 require_admin | GET /api/space/assistant/inbox、POST /memories/{mid}/confirm |
| reports | 4 | require_admin | GET /api/space/reports/weekly、POST /weekly/generate |
| knowledge | 8 | require_admin | GET /related、POST /links/{id}/confirm |
| pages/links/resources | 9 | 公开读 + 管理写 | GET /api/public/pages/{slug} |
| audit | 1 | require_admin | GET /api/audit |
| health | 1 | 公开 | GET /api/health |

**统一约定**：

- 请求体一律 Pydantic 校验（如 `LoginBody` 限长 1–64/1–128，`auth/router.py:19-21`）；
- 错误响应统一 `{detail, error}`（`main.py:113-120`）；
- 列表接口返回裸数组或 `{items,...}` 信封，前端 `asList()` 归一；
- 认证传递：`Authorization: Bearer <access_token>`，无 Cookie 会话；
- AI SSE 事件协议：`{"delta"}`（旧前端唯一识别）+ `{"type":"tool_call|tool_result|notice|error|action_confirmation_required"}`（`engine.py:1-11`）。

---

## 13. 技术选型与设计依据

### 13.1 技术选型表

| 技术 | 实际版本 | 使用位置 | 解决的问题 | 选择原因（代码/文档佐证） |
|---|---|---|---|---|
| Python | 3.13（本地 venv）/3.12-slim（容器） | 全后端 | — | 生态与团队熟悉度；容器锁定 3.12 |
| FastAPI | >=0.115 | 全部路由 | 类型安全路由+自动校验+依赖注入 | Pydantic 原生集成、SSE/StreamingResponse 支持好 |
| pydantic-settings | >=2.2 | `core/config.py` | 配置集中+类型约束 | env_file 零硬编码密钥（`config.py:1-4`） |
| SQLite + WAL + ATTACH | 内置 | 三库 | 单机持久化零运维 | 个人站数据量级下零部署成本；ATTACH 让三库单连接跨 schema JOIN |
| PyJWT | >=2.8 | `security.py` | 无状态双令牌 | HS256 轻量；typ 字段防令牌混用 |
| passlib+bcrypt | 1.7.4/4.0.1 | 密码哈希 | 抗暴力破解 | bcrypt 慢哈希业界默认；pin 4.0.1 规避 passlib 兼容问题 |
| Vue 3 | 3.5.44 | 全前端 | SPA | Composition API 逻辑复用；无 Pinia 因状态量小，模块单例够用 |
| vue-router 4 | 4.6.4 | history 路由 | 深链+嵌套布局 | 嵌套 children 支持 SpaceShell 布局壳 |
| Vite | 8.3.5 | 构建 | 快速构建 | 产物哈希命名配合后端 SPA 回退 |
| three.js | 0.187.0 | 首页视觉 | 3D 场景 | 轻量按需 |
| 自绘 Liquid Glass | 零依赖 | glass/engine.js | iOS 质感折射 | 第三方 UI 库无法定制；算法参考 Aceternity（MIT 已注明 THIRD-PARTY.md） |
| python-docx / pymupdf | 1.1/1.24 | blog/convert.py | docx/pdf 转 Markdown | 本地转换无外部依赖 |
| mutagen | >=1.47 | music 上传 | 读音频时长/元数据 | 纯 Python 无 ffmpeg 依赖 |
| cryptography (Fernet) | >=42 | ai/config_store | API Key 加密入库 | DB 配置优先但密钥不明文 |
| Docker + Compose + Nginx | alpine | deploy/ | 生产部署 | 前后端双容器；Nginx 托管静态+反代+CSP |
| urllib（标准库） | — | ai/engine | 调上游 LLM | 免引入 openai SDK，SSE 逐行解析可控（`engine.py:99-159`） |

### 13.2 协同关系与竞争力

- **类型链贯通**：Pydantic 模型同时充当请求校验、AI 工具 JSON Schema（`registry.py:24-35` `args_model.model_json_schema()`）与文档来源——一处定义三处生效，是本项目最值得展示的工程化设计之一；
- **零外部服务依赖运行**：不依赖 Redis/队列/对象存储，单进程 + 三 SQLite 文件即可完整运行，符合个人自托管场景；
- **核心竞争力构成**：受控 Agent 架构（闸门+确认+审计三重防线）、幂等自愈迁移、多态标签体系、WAL+ATTACH 三库协同、自绘玻璃视觉体系。

---

## 14. 系统安全设计

### 14.1 认证与授权

| 机制 | 实现 | 证据 |
|---|---|---|
| 双令牌 JWT | access 15min / refresh 7d，HS256；payload 含 sub/role/typ/iat/exp；**校验 typ 防止 refresh 冒充 access** | `security.py:30-61` |
| 密码哈希 | bcrypt（passlib CryptContext）；改密需验旧密码且新旧不得相同 | `security.py:11-26`、`auth/router.py:92-113` |
| 登录限流 | 同 IP 15 分钟错 5 次锁 429；只计失败不占成功额度；refresh 接口 60s/30 次防刷 | `auth/router.py:14-16,28-52` |
| RBAC | `require_role("admin")` 依赖工厂；AI 工具再次显式断言 admin | `security.py:83-89`、`guard.py:19-21` |
| 用户存在性校验 | 每次鉴权查库确认用户仍存在（改密后旧 access 虽未过期……注：实际为查库取 role，删除用户即失效） | `security.py:72-80` |

### 14.2 输入与注入防护

- **存储型 XSS**：富文本入库前 HTML 白名单清洗（17 标签/仅 href 白名单协议/拒绝协议相对 URL），解析异常退化为全文转义（`sanitize.py`）；
- **前端渲染**：AI 回复一律 textContent，CSP `script-src 'self'` 禁内联脚本（`ai/router.py:5-7`、`main.py:72-80`）；
- **SQL 注入**：全项目参数化查询（`?` 占位），无字符串拼接 SQL（抽查全部 router/service 确认）；
- **路径安全**：上传文件名清洗 + UUID.hex 无扩展名落盘；下载按 files 表 uuid_name 定位（`cloud/router.py:79-131`）。

### 14.3 上传安全（五层校验）

扩展名白名单 → 流式 512KB 分块 + 20MB 上限（超限即删临时文件）→ MIME 魔数签名校验 → ZIP/Office 文档全量解压预检（防压缩炸弹）→ UUID 落盘（`cloud/router.py:70-133`）。Nginx 对 uploads 目录不可直达（`config.py:20` 注释），下载走带鉴权的 `/cloud/download/{fid}`。

### 14.4 密钥与敏感信息

- 全部密钥经环境变量注入（`.env` 不入库不入 git，AGENTS.md 铁律 #2）；`JWT_SECRET` 生产强制 ≥32 字符否则拒启（`main.py:38-39`）；
- AI API Key 服务端 Fernet 加密存 DB，任何响应/前端不出现（`ai/router.py:3-4`）；
- 工具对文件只暴露元信息，不提供下载地址与磁盘路径（`impl_read.py:7-9`）；
- 上游故障信息只暴露 host 不含密钥（`engine.py:94-96`）。

### 14.5 AI 专项安全

写工具默认关闭（`AGENT_ALLOW_WRITE=False`）、开启后仍必经两阶段确认；幂等键防重放 + 原子抢锁防并发双执行；TTL 300s 过期失效；工具调用全量留痕（含失败）；轮次/次数/超时三重上限（5 轮/6 次/5 秒）；Registry 即白名单，模型无法幻觉出未注册工具。

### 14.6 其他

CORS 显式白名单禁 `*`（`config.py:31-32`）；限流桶 4096 上限防内存撑爆（`ratelimit.py:9`）；安全头 6 件套前后端双层一致；审计日志行锁追加、失败不影响主业务（`audit.py:17-19`）。

**安全缺口（如实）**：refresh token 无服务端吊销机制（登出仅客户端丢弃，`auth/router.py:75-79` 注释自认）；审计日志无轮转；失败登录锁定按 IP 可被代理农场绕过（个人站风险可接受）。

---

## 15. 部署架构

### 15.1 部署架构图

```mermaid
flowchart LR
    subgraph HOST["docker compose 项目 ysblog"]
        subgraph NG["nginx:alpine（ysblog-nginx）"]
            NCONF["nginx.conf：静态+反代+CSP"]
            DIST["挂载 ./frontend/dist:ro"]
        end
        subgraph APP["python:3.12-slim（ysblog-app）"]
            UV["uvicorn --workers 2 :8000（仅容器网络）"]
            MG["lifespan 自动迁移"]
        end
        V1[("./data")]
        V2[("./uploads")]
        V3[("./logs")]
    end
    U["用户 :8081→:80"] --> NG
    NCONF -->|"/api/ proxy_pass"| UV
    UV --- V1 & V2 & V3
```

### 15.2 事实清单与完成度

| 项 | 内容 | 状态 |
|---|---|---|
| Dockerfile | 只拷 app/ + content/（缺 content 资源库会静默返回空——审计教训注释在案 `Dockerfile:14-16`）；数据目录走卷 | 已配置 |
| compose | nginx(8081→80)+app(expose 8000)；env_file=.env；三目录卷挂载 | 已配置 |
| 生产差异 | 关 /docs、JWT_SECRET 强校验、HSTS 可选、信任反代头取真实 IP | 已实现 |
| 大文件 | 音乐上传独立 location 110m | 已配置 |
| **构建验证** | **AGENTS.md 待办 #8 自认"Docker 实际构建未验证"；本次审查亦未执行** | ⚠️ 未验证 |
| 开发态主路径 | 3002 直跑 uvicorn + npm run build（日常实际方式） | ✅ 实际在用 |

结论：**部署架构部分实现**——配置完整自洽但缺一次真实构建验证，答辩演示建议使用本地 3002 直跑路径（见第 20 节演示路径）。

---

## 16. 项目创新点

| # | 创新点 | 传统做法/常见问题 | 本项目方案 | 实现证据 | 完成度 |
|---|---|---|---|---|---|
| 1 | **受控 AI Agent 三重防线** | AI 直连数据库一改了之；或纯聊天无用 | 权限闸门（Registry 白名单+写开关）→ 两阶段确认（幂等+原子抢锁+TTL）→ 全量轨迹审计 | `guard.py`/`actions.py`/`ai_tool_calls` 六态 | ✅ 已实现 |
| 2 | **AI 不编造数字的工程化保证** | 模型幻觉统计值 | 进度/周报/风险数字全部 service 层现算，系统提示词硬规则禁估算，analyst "不算数字"职责纪律 | `context.py:76-92`、`analyst.py:1-13` | ✅ 已实现 |
| 3 | **幂等自愈迁移** | 一次性 ALTER 脚本，换机即崩 | 14 个 `_ensure_*` 每次启动自愈；SQLite 不支持的 CHECK 约束用触发器等价实现且不丢数据 | `migrate_v2.py:521-538` | ✅ 已实现 |
| 4 | **三库协同而不引入重型 DB** | 上来就 MySQL+Redis | WAL + thread-local + ATTACH 跨 schema JOIN，单机零运维 | `database.py` | ✅ 已实现 |
| 5 | **多 Agent 协作开发契约** | AI 改代码靠自觉 | AGENTS.md 铁律/端口分配/隔离库/任务契约模板/已知坑 13 条，本身作为项目交付物 | `AGENTS.md` 全文 | ✅ 已实现 |
| 6 | **自绘 Liquid Glass 视觉体系** | 引 UI 库或贴图 | Canvas SDF 位移贴图 + SVG feDisplacementMap + 共用 filter 三档折射，零依赖 | `glass/engine.js`、`SpaceShell.vue` | ✅ 已实现 |
| 7 | **计划执行闭环** | 计划止步于列表 | AI 生成结构化分阶段计划 → 真实待办算进度 → 风险预警 → 七态调整提案（部分成功+retry） | `plans/adjust.py` | ✅ 已实现 |
| 8 | **主动陪伴助手** | 助手被动问答 | 事件生成（去重/勿扰/优先级）→ ≤80 字气泡（模型或规则降级）→ 收件箱 → 幂等注入对话流 | `assistant/` 四文件 | ✅ 已实现 |
| 9 | 多模态知识关联 | 通常上 embedding | 关键词/标签/同项目共现的无 embedding 轻方案 + 人工确认流 | `knowledge/service.py`、`note_links` | ✅ 已实现（有意取舍） |
| 10 | 多智能体编排/工作流 | — | 路由占位页已注明缺口 | `router.js:54-55` | ⏳ 未来规划 |

---

## 17. 项目核心优势

1. **安全纪律彻底**：从密钥管理（生产拒弱密钥启动）到 AI 写入（三重防线）到上传（五层校验）到 XSS（白名单清洗），安全不是单点而是贯穿所有写路径的默认行为；
2. **可验证性强**：每功能有测试套件与断言数，文档与代码互相引用，接手者（人或 AI）可凭 `AGENTS.md` 快速安全上手——本次审查实测 10 套 252 项断言全绿；
3. **架构取舍清晰**：个人单用户场景下拒绝微服务/重型 DB/消息队列，用模块化单体+ATTACH 三库+惰性过期达成同等能力，复杂度与收益匹配；
4. **AI 与业务同源**：Agent 工具复用 service 层，杜绝"AI 口径 ≠ 页面口径"；降级策略（模型不可用回退规则文案）保证 AI 功能永不阻断主流程。

---

## 18. 当前完成情况

### 18.1 总体完成度

**公开博客 + 数字空间 + AI Agent 主链路：已完成且可运行**（约 90%）；预留分区（页面管理/友链/媒体库/日程/多智能体编排等 6 处）明确标注仅设计（约 10%）；Docker 部署链路配置完整但未实测。

### 18.2 验证记录（本次审查实际执行）

| 验证项 | 结果 |
|---|---|
| test_tools / p21 / engine_unit / probe / upstream_contract / ai_config | 23+13+12+11+9+23 = 91 项全过 |
| test_p23_pagination / test_p24_plan | 37+45 = 82 项全过（PASS/FAIL 0） |
| test_p26_adjust / test_p26_analysis | 75+49 = 124 项全过 |
| 工具矩阵运行时枚举 | 注册 21（读 13/写 8），allowlist 18 全部命中注册表 |
| 前端构建 | `npm run build` 于 2026-12-01 通过（3002 托管最新产物） |
| 3002 实例 | HTTP 200 正常服务 |

### 18.3 已知偏差（文档 vs 代码，本次审查发现）

1. `AGENTS.md` 第 9 节"工具矩阵：注册 16（只读 9/写入 7）"已过时——实测注册 21（读 13/写 8）；`.env.example` 注释（21/18）是准确的那份；
2. AGENTS.md 待办 #4"todos.priority 无 CHECK 约束"**已被 P2.5 触发器方案解决**，待办未勾销；
3. 待办 #2"result_json 400 字预截断"已由 `result_full` 列 + `actions.get(include_full=True)` 解决；
4. 待办 #3"offset 分页并发重复"已由 `after_id` 游标分页缓解（工具参数与描述均在），HTTP 层部分端点仍 offset；
5. 版本口径：VERSION=4.4.4，`migrate_v2.py:541` 注释已称 v5.0 P3.0——版本号未随 AI 阶段推进更新。

---

## 19. 项目存在的问题

| # | 问题 | 影响 | 建议 |
|---|---|---|---|
| 1 | `plan_phases`/`todos` 无物理外键，删除项目不级联清理阶段与关联 | 遗留孤儿数据风险 | 定期清理任务或迁移时重建表加 FK |
| 2 | refresh token 无吊销/黑名单 | 令牌泄露后 7 天内有效 | 加 jti + 服务端撤销表，或缩短 refresh 至 24h |
| 3 | 审计日志单文件追加无轮转 | 长期增长影响检索 | 按月切割或迁移入 SQLite 审计表 |
| 4 | Docker 构建未验证 | 生产部署可信度缺口 | CI 或手动跑一次 compose up 验证并记录 |
| 5 | `ai_tool_calls` 只在单对话维度清理（随对话级联删除 conversation 才删？实际无 FK），长期累积 | 数据膨胀 | 保留期策略 + 清理脚本 |
| 6 | 无分级文件日志与指标监控 | 排障依赖 stdout | 引入结构化日志（logging dictConfig）+ /api/health 扩展健康细节 |
| 7 | 测试对 Windows 本地路径（C:/tmp）有隐含依赖 | 跨平台 CI 受限 | 路径参数化 tempfile |
| 8 | 文档滞后（工具矩阵 16→21、待办 #4 已解决未勾销） | 接手者误判 | 更新 AGENTS.md 第 9 节 |

---

## 20. 后续发展规划

**短期（工程收尾）**：更新 AGENTS.md 过期信息；Docker 构建验证；审计日志轮转；HTTP 端点分页补游标模式。

**中期（功能落地，路由已占位）**：页面管理/友链/媒体资源库（S3）；学习记录与日程视图；计划详情页直接勾选任务；阶段批量调期入口。

**长期（AI 方向）**：多智能体编排与工作流（S4，事件底座已就绪）；知识关联升级（embedding 相似度与共现混合）；AI 周报自动定时生成（当前手动触发 `POST /weekly/generate`）。

**演示路径（现场展示建议顺序）**：

1. 公开博客：首页 → 文章详情 → 音乐播放 → 留言提交；
2. 登录 `/space`（本地 admin/admin）：工作台（时钟/天气/新闻）→ 待办/番茄钟 → 项目与计划进度 → 提醒中心；
3. AI 中心：新建对话 → "帮我建一个 30 天学习计划"（观察确认卡）→ 批准 → 计划页看阶段落库 → 问"我完成了多少"（验证引用工具数字）→ 模型配置面板展示加密存储；
4. 审计面板回看本次 AI 操作轨迹；
5. 技术亮点穿插讲：三库 ATTACH、幂等迁移、两阶段确认、五层上传校验。

---

## 21. 项目技术总结

Y's Space 用约 2.4 万行后端/前端代码（未计依赖）实现了一个"个人数字生活操作系统"的完整闭环：**内容（博客）、效率（待办/计划/专注）、资产（网盘/音乐）、智能（受控 Agent + 陪伴助手）**四象限合一。技术上最有分量的三件事：

1. **把 AI 安全地接入个人数据**——Registry 即白名单、Pydantic 三处生效、两阶段确认防重放、模型禁编造数字的系统性设计，可以直接作为"受控智能体"的参考实现；
2. **纪律驱动的工程化**——幂等迁移、分层纪律、测试即验收、AI 协作契约成文，使项目在多轮 AI Agent 迭代中保持稳定；
3. **复杂度与场景匹配的取舍**——单用户场景下拒绝过度设计（无微服务/无重型依赖/无后台守护进程），用 ATTACH、惰性过期、规则降级达到同等体验。

项目当前处于"主链路完成、工程收尾与预留功能待落地"阶段，适合作为个人全栈 + AI 应用综合能力的展示项目。

---

*附录说明：本文所有文件路径均相对项目根目录 `G:\Yy-blog`；行号基于 2026-12-01 工作区状态（提交 b885a7c 之后的工作区）。AI 模块、架构、安全细节如需更深的引用清单，见正文各节内联标注。*
