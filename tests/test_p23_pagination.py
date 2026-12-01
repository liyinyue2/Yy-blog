"""P2.3 分页与写入统计回归测试（自建临时库，不碰真实数据）。

覆盖：
- 16 条待办可完整返回（回归 P2.2：曾被硬截断到 10 条）
- 35 条数据分页无遗漏、无重复、计数自洽
- returned 恒等于 len(items)
- 字符预算触发缩量时，has_more / next_offset / returned 同步修正
- 多类只读工具统一信封（list_todos / list_projects / list_pomodoro / list_files）
- 写入摘要口径：1 项目 + 16 待办 + 3 阶段 → writes=17
- 优先级取值透传不丢失（0/1/2）

用法：.venv/Scripts/python.exe tests/test_p23_pagination.py
"""
import json
import os
import sys
import tempfile
from pathlib import Path

TMP = tempfile.mkdtemp(prefix="p23-")
os.environ["DATABASE_DIR"] = TMP

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from app.core.database import db                              # noqa: E402
from app.scripts.migrate_v2 import run as migrate             # noqa: E402
from app.modules.ai.tools import registry                      # noqa: E402
from app.modules.ai.tools.executor import execute_tool, _fit, MAX_RESULT_CHARS  # noqa: E402
from app.modules.ai.actions import preview_ops, write_summary   # noqa: E402
from app.modules.workspace import service as workspace_service  # noqa: E402
from app.modules.projects import service as project_service     # noqa: E402
from app.modules.cloud import service as cloud_service          # noqa: E402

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
    now = "2026-12-01T08:00:00"
    # 项目 A：35 条待办，用于分页
    conn.execute("INSERT INTO projects (slug,name,summary,status,progress,visibility)"
                 " VALUES ('paging-a','分页测试项目','','building',0,'private')")
    pid = conn.execute("SELECT id FROM projects WHERE slug='paging-a'").fetchone()["id"]
    for i in range(1, 36):
        conn.execute(
            "INSERT INTO workspace.todos (content,done,due,priority,project_id,created_at)"
            " VALUES (?,0,?,?,?,?)",
            (f"任务 {i:02d}", f"2026-12-{(i % 28) + 1:02d}", i % 3, pid, now))
    # 项目 B：16 条待办（模拟 30 天运动计划：10 条重要 + 6 条普通）
    conn.execute("INSERT INTO projects (slug,name,summary,status,progress,visibility)"
                 " VALUES ('plan-b','30 天运动计划','','building',0,'private')")
    pid2 = conn.execute("SELECT id FROM projects WHERE slug='plan-b'").fetchone()["id"]
    for i in range(1, 17):
        conn.execute(
            "INSERT INTO workspace.todos (content,done,due,priority,project_id,created_at)"
            " VALUES (?,0,?,?,?,?)",
            (f"计划期｜第 {i} 次训练", f"2026-12-{i:02d}", 1 if i <= 10 else 0, pid2, now))
    # 超长内容：独立的项目 C，触发字符预算裁剪
    conn.execute("INSERT INTO projects (slug,name,summary,status,progress,visibility)"
                 " VALUES ('long-c','长文本项目','','building',0,'private')")
    pid3 = conn.execute("SELECT id FROM projects WHERE slug='long-c'").fetchone()["id"]
    for i in range(1, 21):
        conn.execute(
            "INSERT INTO workspace.todos (content,done,due,priority,project_id,created_at)"
            " VALUES (?,0,'',0,?,?)", ("长" * 320 + f"-{i}", pid3, now))
    # 番茄钟 3 条 + 文件 2 个
    for i in range(1, 4):
        conn.execute("INSERT INTO pomodoro_sessions (label,minutes,completed,started_at)"
                     " VALUES (?,25,1,?)", (f"专注 {i}", "2026-12-01T09:00:00"))
    for i in range(1, 3):
        conn.execute("INSERT INTO files (uuid_name,original_name,size,mime,created_at,uploader_id)"
                     " VALUES (?,?,1024,'text/plain','2026-12-01 09:00:00',1)",
                     (f"u{i}", f"文档{i}.txt"))
    conn.commit()
    return pid, pid2, pid3


def page_all(pid, limit):
    """按 next_offset 翻完全部，返回 (ids, pages)。"""
    ids, pages, offset, guard = [], [], 0, 0
    while True:
        ok, data = call("list_todos", {"project_id": pid, "limit": limit, "offset": offset})
        assert ok, data
        pages.append(data)
        ids.extend(t["id"] for t in data["items"])
        if not data["has_more"]:
            break
        offset = data["next_offset"]
        guard += 1
        if guard > 20:
            raise AssertionError("分页未收敛")
    return ids, pages


def main():
    db.init()
    migrate()
    seed()

    print("\n【一】16 条计划待办完整返回（P2.2 回归）")
    conn = db.conn()
    pid2 = conn.execute("SELECT id FROM projects WHERE slug='plan-b'").fetchone()["id"]
    ok, data = call("list_todos", {"project_id": pid2, "limit": 50})
    check("① 16 条全部返回", ok and data["returned"] == 16 and len(data["items"]) == 16,
          f"returned={data.get('returned')} len={len(data.get('items') or [])}")
    check("② total=16 且 has_more=false", data["total"] == 16 and data["has_more"] is False,
          str({k: data.get(k) for k in ("total", "has_more", "next_offset")}))
    check("③ returned 等于 items 数量", data["returned"] == len(data["items"]))
    prios = [t["priority"] for t in data["items"]]
    check("④ 优先级 10×1 + 6×0 完整保留",
          prios.count(1) == 10 and prios.count(0) == 6, str(sorted(prios)))

    print("\n【二】35 条分页：无遗漏、无重复")
    pid = conn.execute("SELECT id FROM projects WHERE slug='paging-a'").fetchone()["id"]
    total_rows = conn.execute(
        "SELECT COUNT(*) n FROM workspace.todos WHERE project_id=?", (pid,)).fetchone()["n"]
    ids, pages = page_all(pid, 20)
    check("⑤ 分页总数与库内一致", len(ids) == total_rows == 35, f"{len(ids)} vs {total_rows}")
    check("⑥ 无重复", len(set(ids)) == len(ids), f"dup={len(ids) - len(set(ids))}")
    check("⑦ 无遗漏（ID 集合相等）", set(ids) == {r["id"] for r in conn.execute(
        "SELECT id FROM workspace.todos WHERE project_id=?", (pid,))})
    check("⑧ 页面数=2（20+15）", [p["returned"] for p in pages] == [20, 15],
          str([p["returned"] for p in pages]))
    check("⑨ 每页 returned == len(items)",
          all(p["returned"] == len(p["items"]) for p in pages))
    check("⑩ 中间页 has_more=true 且 next_offset 衔接",
          pages[0]["has_more"] and pages[0]["next_offset"] == 20
          and pages[1]["next_offset"] is None)
    check("⑪ 翻页提示可执行", "offset=" in (pages[0].get("hint") or ""),
          pages[0].get("hint", ""))

    print("\n【三】单页取全量与默认限制")
    ok, data = call("list_todos", {"project_id": pid2, "limit": 50})
    check("⑫ limit=50 单页取全", data["returned"] == 16)
    ok, data = call("list_todos", {"project_id": pid2})
    check("⑬ 默认 limit=20 时普通查询只回一页且给出下一页", data["limit"] == 20,
          str(data["limit"]))
    ok, data = call("list_todos", {"project_id": pid2, "limit": 999})
    check("⑭ limit 超界被 Schema 拒绝", ok is False, str(data)[:80])

    print("\n【四】字符预算裁剪后计数仍自洽")
    pid3 = conn.execute("SELECT id FROM projects WHERE slug='long-c'").fetchone()["id"]
    ok, data = call("list_todos", {"project_id": pid3, "limit": 50, "offset": 0})
    check("⑮ 长内容触发缩量", ok and data["returned"] < 20, f"returned={data.get('returned')}")
    check("⑯ 缩量后 returned == len(items)", data["returned"] == len(data["items"]))
    check("⑰ 缩量后仍有下一页且 next_offset 连续",
          data["has_more"] is True and data["next_offset"] == data["returned"],
          str({k: data.get(k) for k in ("returned", "has_more", "next_offset")}))
    check("⑱ 缩量有说明", "继续查询" in (data.get("note") or ""), data.get("note", ""))
    raw = json.dumps(data, ensure_ascii=False)
    check("⑲ 结果长度不超过字符预算", len(raw) <= MAX_RESULT_CHARS, f"len={len(raw)}")
    long_ids, long_pages = page_all(pid3, 50)
    check("⑲-2 缩量后翻页仍无遗漏无重复",
          len(long_ids) == 20 and len(set(long_ids)) == 20,
          f"{len(long_ids)} 条 / {len(long_pages)} 页")

    print("\n【五】执行器 _fit 不制造矛盾")
    fake = {"total": 16, "returned": 16,
            "items": [{"id": i, "content": "x" * 200} for i in range(16)],
            "limit": 50, "offset": 0, "has_more": False, "next_offset": None}
    text, cut = _fit(fake)
    out = json.loads(text)
    check("⑳ 裁剪后 returned 恒等于 len(items)",
          cut and out["returned"] == len(out["items"]) < 16, f"returned={out['returned']}")
    check("㉑ 裁剪后 has_more/next_offset 与缺口一致",
          out["has_more"] is True and out["next_offset"] == out["returned"])

    print("\n【六】其他只读工具同一信封")
    ok, data = call("list_projects", {"limit": 1, "offset": 0})
    mins = {"total", "returned", "items", "limit", "offset", "has_more", "next_offset"}
    check("㉒ list_projects 具备分页字段", ok and mins <= set(data), str(sorted(data)))
    check("㉓ list_projects 分页正确", data["returned"] == 1 and data["total"] == 3
          and data["has_more"] is True and data["next_offset"] == 1)
    ok, data = call("list_pomodoro", {"limit": 2})
    check("㉔ list_pomodoro 分页正确", ok and data["returned"] == 2
          and data["total"] == 3 and data["next_offset"] == 2)
    ok, data = call("list_files", {"limit": 1})
    check("㉕ list_files 分页正确", ok and data["returned"] == 1 and data["total"] == 2
          and data["has_more"] is True)
    check("㉖ list_files 不泄露路径", ok and "uuid_name" not in json.dumps(data, ensure_ascii=False))

    print("\n【七】写入摘要口径")
    plan_args = {
        "plan_name": "30 天运动计划", "goal": "建立运动习惯", "total_days": 30,
        "phases": [
            {"name": "适应期", "days": "第 1-7 天",
             "tasks": [{"title": f"任务{i}", "priority": 1} for i in range(5)]},
            {"name": "提升期", "days": "第 8-21 天",
             "tasks": [{"title": f"任务{i}", "priority": 1} for i in range(6)]},
            {"name": "巩固期", "days": "第 22-30 天",
             "tasks": [{"title": f"任务{i}", "priority": 0} for i in range(5)]},
        ],
    }
    s = write_summary("create_learning_plan", plan_args)
    check("㉗ 计划摘要 projects=1 todos=16 phases=3",
          (s["projects"], s["todos"], s["phases"]) == (1, 16, 3), str(s))
    check("㉘ writes=17（阶段不计入）", s["writes"] == 17, str(s))
    check("㉙ ops 仍是 22 个展示项（仅作分层展示）",
          len(preview_ops("create_learning_plan", plan_args)) == 22)
    check("㉚ create_todo 计 1 条待办",
          write_summary("create_todo", {"content": "x"})["writes"] == 1)
    check("㉛ create_project 计 1 个项目",
          write_summary("create_project", {"name": "p"})["projects"] == 1)
    s2 = write_summary("create_project_with_todos",
                       {"name": "p", "todos": [{"title": "a"}, {"title": "b"}]})
    check("㉜ create_project_with_todos 计 1+2=3", s2["writes"] == 3, str(s2))
    check("㉝ update_todo 计 1 项其他变更",
          write_summary("update_todo", {"id": 1})["others"] == 1)
    s3 = write_summary("batch_write", {"ops": [
        {"tool": "create_todo", "args": {"content": "a"}},
        {"tool": "create_project", "args": {"name": "b"}}]})
    check("㉞ batch_write 汇总子项", s3["writes"] == 2, str(s3))

    print("\n【八】优先级透传")
    nid = workspace_service.create_todo("三档优先级", "2026-12-31", 2, False, pid2, source="test")
    row = conn.execute("SELECT priority FROM workspace.todos WHERE id=?", (nid,)).fetchone()
    check("㉟ priority=2 原样落库（不被默认值覆盖）", row["priority"] == 2, str(row["priority"]))
    check("㊱ 写入不改变既有 0/1 取值",
          conn.execute("SELECT COUNT(*) n FROM workspace.todos WHERE project_id=?"
                       " AND priority IN (0,1)", (pid2,)).fetchone()["n"] == 16)

    print(f"\n{'=' * 46}\nPASS {passed} / FAIL {failed}\n{'=' * 46}")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
