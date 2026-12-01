"""P2.5 稳定性硬化回归（隔离库 C:/tmp/p25d，进程内运行，不碰真实数据）。

覆盖：
- 迁移幂等：连续执行两次，数据行数不变
- 审计完整结果：列表只给预览，单条查询/确认重复取得到 result_full
- 优先级约束：workspace 触发器拒绝 0/1/2 之外的写入，且不改历史行
- 删除项目：阶段随项目删除，待办保留且 phase_id 回填 0，其他项目不受影响
- 游标分页：4 个列表工具支持 after_id/next_cursor；50 条边翻页边插入无重复无遗漏

用法：.venv/Scripts/python.exe tests/test_p25_hardening.py
"""
import json
import os
import sqlite3
import sys
from pathlib import Path

DB_DIR = os.environ.get("P25_DB_DIR", "C:/tmp/p25d")
os.environ["DATABASE_DIR"] = DB_DIR

# 仅清理本任务自己的隔离库文件，绝不触碰项目 data/
Path(DB_DIR).mkdir(parents=True, exist_ok=True)
for _p in Path(DB_DIR).glob("*.db*"):
    _p.unlink()

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from app.core.database import db                                  # noqa: E402
from app.modules.ai import actions                                 # noqa: E402
from app.modules.ai.router import get_action, list_tool_calls      # noqa: E402
from app.modules.ai.tools.executor import execute_tool             # noqa: E402
from app.modules.projects import service as project_service        # noqa: E402
from app.modules.workspace import service as workspace_service     # noqa: E402
from app.scripts.migrate_v2 import run as migrate                  # noqa: E402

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


def counts():
    conn = db.conn()
    return tuple(conn.execute(
        f"SELECT COUNT(*) n FROM {table}").fetchone()["n"]
        for table in ("projects", "project_logs", "pomodoro_sessions", "files",
                      "workspace.todos", "workspace.plan_phases", "ai_tool_calls"))


def seed_project(name, n_todos=0, n_phases=0):
    conn = db.conn()
    slug = name.lower().replace(" ", "-")
    conn.execute(
        "INSERT INTO projects (slug,name,summary,status,progress,visibility)"
        " VALUES (?,?,?,'building',0,'private')", (slug, name, ""))
    pid = conn.execute("SELECT id FROM projects WHERE slug=?", (slug,)).fetchone()["id"]
    todo_ids = []
    for i in range(n_todos):
        cur = conn.execute(
            "INSERT INTO workspace.todos (content,done,due,priority,project_id,created_at)"
            " VALUES (?,0,'',0,?,?)", (f"{name} 任务 {i}", pid, "2026-12-01T09:00:00"))
        todo_ids.append(cur.lastrowid)
    phase_ids = []
    for i in range(n_phases):
        cur = conn.execute(
            "INSERT INTO workspace.plan_phases (project_id,name,sort_order)"
            " VALUES (?,?,?)", (pid, f"{name} 阶段 {i}", i))
        phase_ids.append(cur.lastrowid)
    if phase_ids and todo_ids:
        conn.execute("UPDATE workspace.todos SET phase_id=? WHERE id=?",
                     (phase_ids[0], todo_ids[0]))
    conn.commit()
    return pid, todo_ids, phase_ids


def page_cursor(tool, args, limit, key="id"):
    """沿 next_cursor 翻完；每页可插入新行，验证游标快照不被并发写入打乱。"""
    ids, cursors, cursor, guard = [], [], 0, 0
    while True:
        payload = dict(args)
        payload.update({"limit": limit, "after_id": cursor})
        ok, page = call(tool, payload)
        assert ok, page
        ids.extend(i[key] for i in page["items"])
        cursors.append(page.get("next_cursor"))
        if not page["has_more"]:
            break
        assert page["next_cursor"], page
        cursor = page["next_cursor"]
        guard += 1
        assert guard < 40, "分页未收敛"
    return ids, cursors


def main():
    db.init()
    migrate()
    print("\n【一】迁移幂等")
    p0, t0, _ = seed_project("迁移基线", 2, 1)
    before = counts()
    migrate()
    after = counts()
    check("① 连续两次迁移无异常且行数不变", before == after, f"{before} vs {after}")

    conn = db.conn()
    cols = {r[1] for r in conn.execute("PRAGMA table_info(ai_tool_calls)")}
    trg = {r[0] for r in conn.execute(
        "SELECT name FROM workspace.sqlite_master WHERE type='trigger'")}
    check("② result_full 字段已建", "result_full" in cols, str(sorted(cols)))
    check("③ priority 双触发器已建",
          {"trg_todos_priority_insert", "trg_todos_priority_update"} <= trg, str(trg))

    print("\n【二】审计完整结果可取回")
    conn.execute("INSERT INTO ai_conversations (id,title) VALUES (1,'硬化测试')")
    conn.commit()
    long_text = json.dumps({"items": [{"id": i, "text": "长" * 40} for i in range(30)]},
                           ensure_ascii=False)
    assert len(long_text) > 400
    actions.record_read(1, "read-1", "list_todos", {"limit": 1},
                        {"ok": True, "result": long_text, "duration_ms": 3}, USER)
    row = conn.execute("SELECT * FROM ai_tool_calls WHERE tool_call_id='read-1'").fetchone()
    check("④ 预览被截断、完整结果另存",
          len(row["result_json"]) <= 400 and row["result_full"] == long_text,
          f"preview={len(row['result_json'])} full={len(row['result_full'])}")
    listed = actions.list_calls(1)
    one = next(x for x in listed if x["tool_name"] == "list_todos")
    check("⑤ 列表接口不返回全量", "result_full" not in one and len(one["preview"]) <= 400,
          str(sorted(one)))
    http_list = list_tool_calls(1, USER)
    check("⑥ HTTP 列表接口同样轻量",
          all("result_full" not in x for x in http_list), str(len(http_list)))
    detail = actions.get(row["id"])
    check("⑦ 单条查询带完整结果", detail["result_full"] == long_text, str(detail)[:120])
    check("⑧ HTTP 单条查询带完整结果",
          get_action(row["id"], USER)["result_full"] == long_text)

    aid = actions.create_pending(1, "write-1", "list_todos", {"limit": 1}, USER)["id"]
    original = actions.execute_tool
    actions.execute_tool = lambda *a, **k: {
        "ok": True, "result": long_text, "duration_ms": 1, "truncated": False}
    try:
        out = actions.confirm(aid, USER, "test")
    finally:
        actions.execute_tool = original
    written = conn.execute("SELECT * FROM ai_tool_calls WHERE id=?", (aid,)).fetchone()
    again = actions.confirm(aid, USER, "test")
    check("⑨ 确认写入完整结果、预览仍短",
          written["result_full"] == long_text and len(written["result_json"]) <= 400)
    check("⑩ 重复确认也返回完整结果",
          out["result"] == long_text and again["result"] == long_text)

    print("\n【三】todos.priority 约束")
    for prio in (0, 1, 2):
        workspace_service.create_todo(f"优先级 {prio}", "", prio, False, 0, source="test")
    ok_values = [r[0] for r in conn.execute(
        "SELECT priority FROM workspace.todos WHERE content LIKE '优先级 %'")]
    check("⑪ 0/1/2 均照常写入", sorted(ok_values) == [0, 1, 2], str(ok_values))
    before_bad = counts()[4]
    for sql, params in (
        ("INSERT INTO workspace.todos (content,done,priority,created_at) VALUES ('非法',0,9,?)",
         ("2026-12-01T09:00:00",)),
        ("UPDATE workspace.todos SET priority=7 WHERE content='优先级 1'", ()),
    ):
        try:
            conn.execute(sql, params)
            check("⑫ 非法优先级被拒绝", False, "未触发约束")
        except sqlite3.IntegrityError:
            check("⑫ 非法优先级被拒绝", True)
    check("⑬ 拒绝后无脏行、无数据丢失", counts()[4] == before_bad,
          f"{counts()[4]} vs {before_bad}")

    print("\n【四】删除项目的关联清理")
    doomed, doomed_todos, doomed_phases = seed_project("待删项目", 3, 2)
    spare, spare_todos, spare_phases = seed_project("保留项目", 2, 1)
    conn.execute("INSERT INTO project_logs (project_id,title,log_date) VALUES (?,?,?)",
                 (doomed, "开发日志", "2026-12-01"))
    conn.commit()
    result = project_service.delete(doomed, user=USER, ip="test")
    check("⑭ 删除返回成功", result == {"ok": True, "deleted": doomed}, str(result))
    check("⑮ 项目与日志已删除",
          conn.execute("SELECT COUNT(*) n FROM projects WHERE id=?", (doomed,)).fetchone()["n"] == 0
          and conn.execute("SELECT COUNT(*) n FROM project_logs WHERE project_id=?",
                           (doomed,)).fetchone()["n"] == 0)
    check("⑯ 该项目阶段已清理",
          conn.execute("SELECT COUNT(*) n FROM workspace.plan_phases WHERE project_id=?",
                       (doomed,)).fetchone()["n"] == 0)
    left = [dict(r) for r in conn.execute(
        "SELECT id, content, phase_id, project_id FROM workspace.todos WHERE id IN (%s)"
        % ",".join("?" * len(doomed_todos)), doomed_todos)]
    check("⑰ 待办本体保留", len(left) == 3 and all(t["content"] for t in left), str(left))
    check("⑱ phase_id 全部回填 0", all(t["phase_id"] == 0 for t in left), str(left))
    check("⑲ 其他项目的阶段/待办未受影响",
          conn.execute("SELECT COUNT(*) n FROM workspace.plan_phases WHERE id=?",
                       (spare_phases[0],)).fetchone()["n"] == 1
          and conn.execute("SELECT COUNT(*) n FROM workspace.todos WHERE id=?",
                           (spare_todos[0],)).fetchone()["n"] == 1)
    check("⑳ 重复删除不报错也不误删",
          project_service.delete(doomed, user=USER)["ok"] is False
          and conn.execute("SELECT COUNT(*) n FROM workspace.plan_phases WHERE project_id=?",
                           (spare,)).fetchone()["n"] == 1)

    print("\n【五】游标分页：50 条边翻页边插入")
    cursor_pid, seed_ids, _ = seed_project("游标测试", 50, 0)
    seen, inserted, cursor, guard = [], [], 0, 0
    while True:
        ok, page = call("list_todos", {"project_id": cursor_pid, "limit": 7,
                                       "after_id": cursor})
        assert ok, page
        seen.extend(item["id"] for item in page["items"])
        # 每翻一页插入一条 id 更大的新行，模拟并发写入；游标不应回读它们
        cur = conn.execute(
            "INSERT INTO workspace.todos (content,done,due,priority,project_id,created_at)"
            " VALUES (?,0,'',0,?,?)", (f"并发插入 {guard}", cursor_pid,
                                      "2026-12-01T09:00:00"))
        inserted.append(cur.lastrowid)
        conn.commit()
        if not page["has_more"]:
            break
        assert page["next_cursor"], page
        cursor = page["next_cursor"]
        guard += 1
        assert guard < 40, "分页未收敛"
    check("㉑ 原 50 条全部取到", set(seed_ids) <= set(seen), f"{len(set(seed_ids) & set(seen))}/50")
    check("㉒ 无重复", len(seen) == len(set(seen)), f"dup={len(seen) - len(set(seen))}")
    check("㉓ 并发插入的新行未被回读",
          not (set(inserted) & set(seen)), str(sorted(set(inserted) & set(seen))))
    ok, p1 = call("list_todos", {"project_id": cursor_pid, "limit": 7})
    check("㉔ 信封含 next_cursor 与 after_id",
          "next_cursor" in p1 and p1["after_id"] == 0 and p1["next_cursor"] == p1["items"][-1]["id"],
          str(sorted(p1)))
    p2 = call("list_todos", {"project_id": cursor_pid, "limit": 7,
                             "after_id": p1["next_cursor"]})[1]
    check("㉕ next_cursor 提示模型用 after_id",
          "after_id=" in (p2.get("hint") or ""), p2.get("hint", ""))
    check("㉖ offset 模式仍兼容",
          "offset=" in (call("list_todos", {"project_id": cursor_pid, "limit": 7,
                                            "offset": 7})[1].get("hint") or ""))

    print("\n【六】其余三个列表工具的游标")
    all_project_ids = [r[0] for r in conn.execute("SELECT id FROM projects")]
    pids, _ = page_cursor("list_projects", {}, 3)
    check("㉗ list_projects 游标无重无漏",
          sorted(pids) == sorted(all_project_ids) and len(pids) == len(set(pids)),
          f"{len(pids)} vs {len(all_project_ids)}")
    for i in range(25):
        conn.execute(
            "INSERT INTO files (uuid_name,original_name,size,mime,created_at,uploader_id)"
            " VALUES (?,?,1024,'text/plain','2026-12-01 09:00:00',1)",
            (f"p25-u{i}", f"p25-{i}.txt"))
    conn.commit()
    file_ids = [r[0] for r in conn.execute("SELECT id FROM files")]
    fids, _ = page_cursor("list_files", {}, 6)
    check("㉘ list_files 游标无重无漏",
          sorted(fids) == sorted(file_ids) and len(fids) == len(set(fids)),
          f"{len(fids)} vs {len(file_ids)}")
    for i in range(25):
        conn.execute(
            "INSERT INTO pomodoro_sessions (label,minutes,completed,started_at)"
            " VALUES (?,25,1,'2026-12-01T09:00:00')", (f"专注 {i}",))
    conn.commit()
    pomo_ids = [r[0] for r in conn.execute("SELECT id FROM pomodoro_sessions")]
    mids, _ = page_cursor("list_pomodoro", {}, 6)
    check("㉙ list_pomodoro 游标无重无漏",
          sorted(mids) == sorted(pomo_ids) and len(mids) == len(set(mids)),
          f"{len(mids)} vs {len(pomo_ids)}")

    print(f"\n{'=' * 46}\nPASS {passed} / FAIL {failed}\n{'=' * 46}")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
