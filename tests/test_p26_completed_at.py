"""P2.6 完成时间与周报口径测试（自建临时库，不碰真实数据）。

覆盖：
① 新建 done=True 的任务有 completed_at
② 未完成任务 completed_at 为空
③ 完成时写入、撤销完成时清空
④ 重复标记完成不重置时间
⑤ 历史回填：done=1 有值（due→created_at），done=0 为空
⑥ 迁移连跑两次，数据行数与值不变
⑦ 周报本周完成数与 completed_at 一致，completed_by_due 仍可对比

用法：.venv/Scripts/python.exe tests/test_p26_completed_at.py
"""
import os
import sys
import tempfile
from pathlib import Path

TMP = tempfile.mkdtemp(prefix="p26-")
os.environ["DATABASE_DIR"] = TMP

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from app.core.database import db                                  # noqa: E402
from app.scripts.migrate_v2 import (                              # noqa: E402
    _ensure_todo_completed_at, run as migrate,
)
from app.modules.workspace import service as workspace_service    # noqa: E402
from app.modules.reports import service as reports                # noqa: E402

WEEK_START = "2026-11-24"      # 周一
WEEK_END = "2026-11-30"        # 周日
passed = 0
failed = 0


def check(name, cond, detail=""):
    global passed, failed
    if cond:
        passed += 1
        print(f"  ✓ {name}")
    else:
        failed += 1
        print(f"  ✗ {name}  {detail}")


def one(sql, params=()):
    return db.conn().execute(sql, params).fetchone()


def completed_of(tid):
    row = one("SELECT completed_at FROM workspace.todos WHERE id = ?", (tid,))
    return row["completed_at"] if row else None


def toggle(tid, done):
    t = workspace_service.get_todo(tid)
    return workspace_service.update_todo(
        tid, t["content"], done, t["due"], t["priority"], t["project_id"],
        source="test")


def insert_legacy(content, done, due, completed_at, created_at):
    cur = db.conn().execute(
        "INSERT INTO workspace.todos"
        " (content, done, due, priority, project_id, created_at, completed_at)"
        " VALUES (?,?,?,?,?,?,?)",
        (content, done, due, 0, 0, created_at, completed_at))
    return cur.lastrowid


def main():
    migrate(quiet=True)

    print("\n[1] 新建任务")
    a = workspace_service.create_todo("完成创建", done=True, source="test")
    created_at = one("SELECT created_at FROM workspace.todos WHERE id = ?", (a,))["created_at"]
    check("① 新建 done=True 有 completed_at", bool(completed_of(a)), completed_of(a))
    check("① completed_at 与 created_at 同格式/同值", completed_of(a) == created_at,
          (completed_of(a), created_at))
    b = workspace_service.create_todo("未完成创建", done=False, source="test")
    check("② 未完成任务 completed_at 为空", completed_of(b) == "", completed_of(b))

    print("\n[2] 完成 / 撤销完成")
    c = workspace_service.create_todo("待完成", done=False, source="test")
    check("③ 初始为空", completed_of(c) == "", completed_of(c))
    check("③ 标记完成成功", toggle(c, True))
    c_done = completed_of(c)
    check("③ 完成时写入", bool(c_done), c_done)
    check("③ 撤销完成成功", toggle(c, False))
    check("③ 撤销完成时清空", completed_of(c) == "", completed_of(c))

    print("\n[3] 重复标记完成")
    d = workspace_service.create_todo("已完成", done=True, source="test")
    fixed = "2026-01-01T00:00:00"
    db.conn().execute(
        "UPDATE workspace.todos SET completed_at = ? WHERE id = ?", (fixed, d))
    db.conn().commit()
    check("④ 再次标记完成", toggle(d, True))
    check("④ 重复标记完成不重置时间", completed_of(d) == fixed, completed_of(d))

    print("\n[4] 历史回填")
    id_due = insert_legacy("历史-due", 1, "2026-11-20", "", "2026-11-10T09:00:00")
    id_created = insert_legacy("历史-created_at", 1, "", "", "2026-11-11T09:00:00")
    id_open = insert_legacy("历史-未完成", 0, "2026-11-22", "", "2026-11-12T09:00:00")
    id_stale = insert_legacy("历史-未完成但有脏值", 0, "", "2026-11-01T00:00:00",
                             "2026-11-13T09:00:00")
    db.conn().commit()
    backfilled = _ensure_todo_completed_at(db.conn())
    check("⑤ 本次回填 2 行", backfilled == 2, backfilled)
    check("⑤ done=1 优先用 due", completed_of(id_due) == "2026-11-20", completed_of(id_due))
    check("⑤ due 为空用 created_at",
          completed_of(id_created) == "2026-11-11T09:00:00", completed_of(id_created))
    check("⑤ done=0 保持为空", completed_of(id_open) == "", completed_of(id_open))
    check("⑤ done=0 脏值被清空", completed_of(id_stale) == "", completed_of(id_stale))
    check("⑤ 再次回填不重复计数", _ensure_todo_completed_at(db.conn()) == 0)

    print("\n[5] 迁移幂等")
    before = [tuple(r) for r in db.conn().execute(
        "SELECT id, content, done, completed_at FROM workspace.todos ORDER BY id")]
    migrate(quiet=True)
    migrate(quiet=True)
    after = [tuple(r) for r in db.conn().execute(
        "SELECT id, content, done, completed_at FROM workspace.todos ORDER BY id")]
    check("⑥ 迁移两次行数不变", len(before) == len(after), (len(before), len(after)))
    check("⑥ 迁移两次值不变", before == after)

    print("\n[6] 周报口径")
    rows = [
        ("提前完成 A", 1, "2026-10-01", "2026-11-25T12:00:00"),
        ("按期完成 B", 1, "2026-11-26", "2026-11-26T12:00:00"),
        ("延后完成 C", 1, "2026-11-27", "2026-12-02T12:00:00"),
        ("提前完成 D", 1, "2026-10-05", "2026-11-27T12:00:00"),
        ("未完成 E", 0, "2026-11-25", ""),
    ]
    for content, done, due, completed_at in rows:
        insert_legacy(content, done, due, completed_at, "2026-11-01T09:00:00")
    db.conn().commit()

    live = reports.compute(WEEK_START, WEEK_END, today="2026-12-05")
    t = live["tasks"]
    check("⑦ 本周完成 3 项（按 completed_at）", t["completed"] == 3, t["completed"])
    check("⑦ 旧口径 completed_by_due = 2", t["completed_by_due"] == 2,
          t["completed_by_due"])
    check("⑦ due_done 仍为旧口径兼容别名", t["due_done"] == t["completed_by_due"],
          (t["due_done"], t["completed_by_due"]))
    db_n = one(
        "SELECT COUNT(*) n FROM workspace.todos WHERE done = 1"
        " AND completed_at <> '' AND substr(completed_at,1,10) BETWEEN ? AND ?",
        (WEEK_START, WEEK_END))["n"]
    check("⑦ 与库内 completed_at 计数一致", t["completed"] == db_n, (t["completed"], db_n))
    summary = reports.build_summary(WEEK_START, WEEK_END, t, live["focus"], live["advice"])
    check("⑦ summary 含本周完成数", "完成 3 项" in summary, summary)
    check("⑦ summary 含旧口径对比", "按期 2 项" in summary, summary)
    check("⑦ caveats 说明历史估算", any("completed_at" in c and "估算" in c
                                       for c in live["caveats"]), live["caveats"])

    print(f"\n===== 通过 {passed} / 失败 {failed} =====")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
