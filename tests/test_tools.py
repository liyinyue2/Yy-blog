"""五个只读工具的行为测试（自建临时库，不碰真实数据）。

覆盖：
- search_space：六类聚合、结构统一、各类独立降级（某表坏掉不影响其他）
- list_todos：真实数据、状态筛选、空数据、日期格式、数量上限
- list_projects：状态、技术栈、字段完整性
- list_pomodoro：历史、今日完成数、时长合计、空数据
- list_files：名称/类型/大小/时间，且**不得出现路径或下载地址**
- 数据库缺字段时给出可操作提示，而不是裸 OperationalError

用法：python tests/test_tools.py
"""
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

TMP = tempfile.mkdtemp(prefix="tools-")
os.environ["DATABASE_DIR"] = TMP

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from app.core.database import db                      # noqa: E402
from app.modules.ai.tools import registry              # noqa: E402
from app.modules.ai.tools.executor import execute_tool  # noqa: E402
from app.scripts.migrate_v2 import run as migrate      # noqa: E402

USER = {"id": 1, "username": "admin", "role": "admin"}
passed = 0
failed = 0


def check(name, cond, detail=""):
    global passed, failed
    if cond:
        passed += 1
        print(f"  PASS  {name}")
    else:
        failed += 1
        print(f"  FAIL  {name}  {detail}")


def call(tool, args=None):
    r = execute_tool(tool, args or {}, USER)
    try:
        return r["ok"], json.loads(r["result"])
    except ValueError:
        return r["ok"], {"raw": r["result"]}


def seed():
    conn = db.conn()
    conn.execute("INSERT INTO articles (slug,title,summary,content,published_at,kind,views,category_id)"
                 " VALUES ('agent-note','Agent 架构笔记','讲 Agent 的分层','<p>x</p>',"
                 "'2026-11-01 10:00:00','article',3,1)")
    conn.execute("INSERT INTO projects (slug,name,summary,tech_stack,status,progress,visibility)"
                 " VALUES ('ys-space','Y''s Space','个人数字空间，含 Agent 能力','[\"Vue\",\"FastAPI\"]',"
                 "'building',60,'public')")
    conn.execute("INSERT INTO files (uuid_name,original_name,size,mime,created_at,uploader_id)"
                 " VALUES ('u1','季度报告.pdf',2048,'application/pdf','2026-11-02 09:00:00',1)")
    conn.execute("INSERT INTO music.tracks (title,artist,album,duration,file_path,created_at)"
                 " VALUES ('夜曲','测试歌手','专辑A',180,'/secret/path.mp3','2026-11-01 00:00:00')")
    conn.execute("INSERT INTO workspace.notes (title,content,created_at,updated_at)"
                 " VALUES ('Agent 设计原则','正文内容…','2026-11-03 08:00:00','2026-11-03 08:00:00')")
    conn.execute("INSERT INTO workspace.todos (content,done,due,priority,created_at)"
                 " VALUES ('补充 Agent 测试',0,'2026-12-09',2,'2026-11-04 07:00:00')")
    conn.execute("INSERT INTO workspace.todos (content,done,due,priority,created_at)"
                 " VALUES ('已完成的事',1,'',0,'2026-11-04 07:10:00')")
    conn.execute("INSERT INTO pomodoro_sessions (label,minutes,completed,started_at)"
                 " VALUES ('写测试',25,1,'2026-11-04 09:00:00')")
    conn.execute("INSERT INTO pomodoro_sessions (label,minutes,completed,started_at)"
                 " VALUES ('读文档',15,0,'2026-11-04 10:00:00')")
    conn.commit()


def main():
    db.init()
    migrate(quiet=True)
    seed()
    print(f"工具测试（临时库 {TMP}）")

    # ---------- search_space ----------
    ok, data = call("search_space", {"q": "Agent"})
    types = [g["type"] for g in data.get("groups", [])]
    check("① 聚合搜索同时命中文章/笔记/项目/待办",
          ok and {"article", "note", "project", "todo"} <= set(types), str(types))
    check("② 分组结构统一（type/label/count/items）",
          all(set(g) >= {"type", "label", "count", "items"} for g in data["groups"]),
          str(data["groups"][:1]))
    check("③ 命中数等于各组之和",
          data["hit"] == sum(g["count"] for g in data["groups"]), str(data["hit"]))
    check("④ 文章链接使用 SPA 路由 /post/<slug>",
          any(it.get("url", "").startswith("/post/") for g in data["groups"]
              for it in g["items"] if g["type"] == "article"), str(data["groups"]))

    ok, data = call("search_space", {"q": "测试歌手"})
    check("⑤ 音乐按歌手命中", ok and any(g["type"] == "track" for g in data["groups"]),
          str([g["type"] for g in data["groups"]]))

    ok, data = call("search_space", {"q": "季度报告"})
    check("⑥ 文件按文件名命中且不含路径",
          ok and any(g["type"] == "file" for g in data["groups"])
          and "path" not in json.dumps(data).lower(), json.dumps(data)[:120])

    ok, data = call("search_space", {"q": "根本不存在的关键词XYZ"})
    check("⑦ 无结果时返回空数组且不报错", ok and data["hit"] == 0, str(data)[:100])

    # 降级：干掉音乐表，其余类别仍应返回
    db.conn().execute("DROP TABLE music.tracks")
    db.conn().commit()
    ok, data = call("search_space", {"q": "Agent"})
    degraded = [d["group"] for d in data.get("degraded", [])]
    check("⑧ 单表异常只降级该类，其他照常返回",
          ok and "音乐" in degraded and len(data["groups"]) >= 2, f"{degraded} {len(data.get('groups', []))}")

    # ---------- list_todos ----------
    ok, data = call("list_todos", {"limit": 10})
    check("⑨ 待办总数正确", ok and data["total"] == 2, str(data.get("total")))
    check("⑩ 日期与优先级字段完整",
          ok and all(k in data["items"][0] for k in ("id", "content", "done", "due", "priority")),
          str(data["items"][0]))

    ok, data = call("list_todos", {"limit": 10, "done": 0})
    check("⑪ 状态筛选：未完成仅 1 条", ok and data["returned"] == 1
          and data["items"][0]["done"] is False, str(data)[:120])

    ok, data = call("list_todos", {"limit": 10, "done": 1})
    check("⑫ 状态筛选：已完成仅 1 条", ok and data["returned"] == 1
          and data["items"][0]["done"] is True, str(data)[:120])

    ok, data = call("list_todos", {"limit": 1})
    check("⑬ 数量上限生效（limit=1 只返回 1 条，total 仍为全量）",
          ok and data["returned"] == 1 and data["total"] == 2, str(data)[:120])

    # ---------- list_projects ----------
    ok, data = call("list_projects", {})
    proj = data["items"][0] if ok and data["items"] else {}
    check("⑭ 项目含名称/状态/进度", proj.get("name") == "Y's Space"
          and proj.get("status") == "building" and proj.get("progress") == 60, str(proj))
    check("⑮ 技术栈已解析为数组", proj.get("tech") == ["Vue", "FastAPI"], str(proj.get("tech")))

    ok, data = call("list_projects", {"visibility": "private"})
    check("⑯ 可见性筛选可用（private 应为空）", ok and data["total"] == 0, str(data)[:80])

    # ---------- list_pomodoro ----------
    ok, data = call("list_pomodoro", {"limit": 10})
    check("⑰ 番茄钟历史返回 2 条", ok and data["total"] == 2 and data["returned"] == 2,
          str(data)[:100])
    check("⑱ 时长合计正确（25+15=40）", data.get("returned_minutes") == 40,
          str(data.get("returned_minutes")))
    check("⑲ 今日完成数存在且为整数", isinstance(data.get("today_completed"), int),
          str(data.get("today_completed")))

    # ---------- list_files ----------
    ok, data = call("list_files", {})
    f = data["items"][0] if ok and data["items"] else {}
    check("⑳ 文件元信息完整（名称/大小/类型/时间）",
          f.get("name") == "季度报告.pdf" and f.get("size") == 2048
          and f.get("type") == "application/pdf" and f.get("created_at"), str(f))
    check("㉑ 文件结果不含下载地址或磁盘路径",
          not any(k in json.dumps(data).lower() for k in ("uuid_name", "file_path", "download", "/secret")),
          json.dumps(data)[:160])

    # ---------- 空库 ----------
    conn = db.conn()
    for t in ("workspace.todos", "pomodoro_sessions"):
        conn.execute(f"DELETE FROM {t}")
    conn.commit()
    ok1, d1 = call("list_todos", {})
    ok2, d2 = call("list_pomodoro", {})
    check("㉒ 空数据返回 0 条而不报错",
          ok1 and d1["total"] == 0 and ok2 and d2["total"] == 0, f"{d1} {d2}")

    # ---------- 缺字段 ----------
    conn.execute("ALTER TABLE workspace.todos DROP COLUMN project_id")
    conn.commit()
    ok, data = call("list_todos", {})
    check("㉓ 缺字段时给出可操作提示（非裸 OperationalError）",
          not ok and "迁移" in json.dumps(data, ensure_ascii=False),
          json.dumps(data, ensure_ascii=False)[:160])

    print(f"\n结果：{passed} 通过 / {failed} 失败")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
