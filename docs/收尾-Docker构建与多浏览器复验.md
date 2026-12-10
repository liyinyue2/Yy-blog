# 收尾：Docker 构建实测与多浏览器玻璃复验（2026-12-10）

> AGENTS.md §9 遗留第 2 条的两项收尾。环境：Windows + Docker Desktop（引擎 29.8.2）、Playwright chromium/firefox/webkit。

## 1. Docker 构建实测（此前"未验证"）

- `docker compose build app` 成功：python:3.12-slim → pip 装 requirements（27.7s）→ COPY app/ + content/ → 镜像 `yy-blog-app:latest`。
- 冒烟：`docker run` 起容器，**隔离卷**（DATABASE_DIR/UPLOAD_DIR/LOG_DIR 指 /tmp，不用 compose 默认的真实 data/ 挂载——铁律 1），`--env-file .env` 与生产一致：
  - `GET /api/health` → `{"status":"ok"}`
  - `GET /api/public/resources` → 200（验证 Dockerfile:16 的 `COPY content/` 在位，R1 遗留不复发）
- **未跑 `docker compose up`**：compose 把 `./data ./uploads ./logs` 以卷挂进容器，属真实数据写入路径，本机验证一律不用；部署请在服务器上做。

## 2. 实测揪出的真 bug：多 worker 冷启动迁移竞态（已修）

- 现象：首建库 + `--workers 2` 时容器启动即崩：`sqlite3.OperationalError: duplicate column name: completed_at`（migrate_v2.py:318）。
- 根因：两个 worker 进程同时跑 lifespan 迁移；A 进程 ALTER 加列尚未提交时，B 进程的 PRAGMA 守卫读到旧表结构，随后 ALTER 撞重复列。单进程本地复现不了（C:/tmp 隔离库连跑两次均绿）。
- 修复：migrate_v2 重构为 `_run_once(conn, quiet)` + 新 `run()` 包装：捕获 `OperationalError` 中 `duplicate column` / `database is locked`，退避重试（1s/2s/3s，至多 4 次）；守卫本身幂等，重试即收敛。其他报错原样上抛。
- 回归：test_p24_plan 45/0、test_s3_calendar 26/0、test_s3_flows 42/0；隔离库连跑两次 run() 绿；重建镜像后冒烟容器 Up 稳定。

## 3. 多浏览器玻璃复验

- 安装 playwright firefox + webkit（`python -m playwright install firefox webkit`）。
- `.run/probe_browsers.py`：/space（登录态）与 / 各截 firefox / webkit 一页：`.run/audit/mb-{firefox,webkit}-{space,root}.png`。
- 结论：两引擎布局完整、玻璃卡片/侧栏/dock/时钟渲染正常，无白板岛、无错位；webkit 下折射观感比 chromium 平（Safari 对 svg backdrop 的实现差异），属可接受降级，不影响功能。

## 4. 遗留（不变）

- dist 历史 hash 产物未清理、`.wb-work/` 未进 .gitignore；music.css 死规则（.np-range/.mp-range/.mp-edge）；app/main.py OpenAPI version 仍 "2.0"（记录未改）。
- Docker Desktop 本机已被本次验证启动并保持运行；镜像 yy-blog-app:latest 保留（占用磁盘约数百 MB，如需清理 `docker rmi yy-blog-app`）。
