"""P2.4 计划持久化与进度跟踪测试（自建临时库，不碰真实数据）。

覆盖：
- 阶段表/字段迁移幂等
- create_learning_plan 落库 3 个阶段并关联 5/6/5 条任务
- 进度全部由 done/due 现算：完成一项后完成率随之变化
- 逾期识别、当前/下一阶段
- 三个计划工具（详情 / 进度 / 阶段任务）
- 调整建议为规则驱动（逾期、落后、下一阶段临近、全部完成）
- 老数据回填：匹配报告 → 执行 → 幂等 → 不动非计划项目 → project_id 不被改写

用法：.venv/Scripts/python.exe tests/test_p24_plan.py
"""
import json
import os
import sys
import tempfile
from datetime import date, timedelta
from pathlib import Path

TMP = tempfile.mkdtemp(prefix="p24-")
os.environ["DATABASE_DIR"] = TMP

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from app.core.database import db                                  # noqa: E402
from app.scripts.migrate_v2 import run as migrate                 # noqa: E402
from app.modules.ai.tools import registry                         # noqa: E402
from app.modules.ai.tools.executor import execute_tool            # noqa: E402
from app.modules.ai.tools.impl_write import (                     # noqa: E402
    CreateLearningPlanArgs, _create_learning_plan,
)
from app.modules.plans import service as plan_service             # noqa: E402
from app.modules.projects import service as project_service       # noqa: E402
from app.modules.workspace import service as workspace_service    # noqa: E402
from app.scripts import backfill_plan_phases as backfill          # noqa: E402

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


TODAY = date.today()
PLAN = {
    "plan_name": "30 天运动计划",
    "goal": "建立规律运动习惯，提升心肺与力量",
    "total_days": 30,
    "phases": [
        {"name": "适应期", "days": "第 1-7 天", "objective": "建立运动习惯",
         "deliverable": "完成 4 次训练",
         "tasks": [{"title": f"适应任务{i}", "due": (TODAY + timedelta(days=i)).isoformat(),
                    "priority": 1 if i <= 3 else 0} for i in range(1, 6)]},
        {"name": "提升期", "days": "第 8-21 天", "objective": "逐步加量",
         "deliverable": "完成体能测试",
         "tasks": [{"title": f"提升任务{i}", "due": (TODAY + timedelta(days=7 + i)).isoformat(),
                    "priority": 1} for i in range(1, 7)]},
        {"name": "巩固期", "days": "第 22-30 天", "objective": "巩固成果",
         "deliverable": "完成总结",
         "tasks": [{"title": f"巩固任务{i}", "due": (TODAY + timedelta(days=21 + i)).isoformat(),
                    "priority": 0} for i in range(1, 6)]},
    ],
}


def seed_legacy():
    """模拟 P2.1 老数据：只有「阶段｜任务」前缀，没有阶段实体。"""
    conn = db.conn()
    conn.execute("INSERT INTO projects (slug,name,summary,status,progress,visibility,created_at)"
                 " VALUES ('legacy-plan','老计划','','building',0,'private','2026-11-20 10:00:00')")
    pid = conn.execute("SELECT id FROM projects WHERE slug='legacy-plan'").fetchone()["id"]
    rows = [("第一阶段", 3), ("第二阶段", 2)]
    for name, n in rows:
        for i in range(1, n + 1):
            conn.execute(
                "INSERT INTO workspace.todos (content,done,due,priority,project_id,created_at)"
                " VALUES (?,0,?,0,?,?)",
                (f"{name}｜任务{i}", f"2026-11-{20 + i:02d}", pid, "2026-11-20 10:00:00"))
    # 一个无关的普通项目
    conn.execute("INSERT INTO projects (slug,name,summary,status,progress,visibility)"
                 " VALUES ('plain','普通项目','','idea',0,'public')")
    plain = conn.execute("SELECT id FROM projects WHERE slug='plain'").fetchone()["id"]
    conn.execute("INSERT INTO workspace.todos (content,done,due,priority,project_id,created_at)"
                 " VALUES ('随手一条',0,'',0,?,'2026-11-21 10:00:00')", (plain,))
    conn.commit()
    return pid, plain


def main():
    db.init()
    migrate()
    migrate()   # 幂等：重复执行不应报错

    print("\n【一】迁移结构")
    conn = db.conn()
    tables = {r[0] for r in conn.execute(
        "SELECT name FROM workspace.sqlite_master WHERE type='table'")}
    cols = {r[1] for r in conn.execute("PRAGMA workspace.table_info(todos)")}
    check("① plan_phases 表存在", "plan_phases" in tables, str(tables))
    check("② todos.phase_id 字段存在", "phase_id" in cols, str(sorted(cols)))
    idx = {r[0] for r in conn.execute(
        "SELECT name FROM workspace.sqlite_master WHERE type='index'")}
    check("③ 阶段索引已建", "idx_plan_phase_project" in idx, str(idx))

    print("\n【二】计划写入与阶段关联")
    args = CreateLearningPlanArgs.model_validate(PLAN)
    res = _create_learning_plan(args)
    pid = res["project"]["id"]
    detail = plan_service.plan_detail(pid)
    check("④ 三个阶段落库", detail["plan"]["phase_count"] == 3,
          str(detail["plan"]))
    counts = [p["total"] for p in detail["phases"]]
    check("⑤ 阶段任务数 5/6/5", counts == [5, 6, 5], str(counts))
    check("⑥ 总任务数 16", detail["progress"]["total"] == 16, str(detail["progress"]))
    linked = conn.execute("SELECT COUNT(*) n FROM workspace.todos"
                          " WHERE project_id=? AND phase_id>0", (pid,)).fetchone()["n"]
    check("⑦ 16 条任务全部关联到阶段", linked == 16, str(linked))
    check("⑧ 任务 phase_id 属于本项目",
          conn.execute("SELECT COUNT(*) n FROM workspace.todos t"
                       " LEFT JOIN workspace.plan_phases p ON p.id=t.phase_id"
                       " WHERE t.project_id=? AND (p.id IS NULL OR p.project_id<>?)",
                       (pid, pid)).fetchone()["n"] == 0)
    dates = [(p["start_date"], p["end_date"]) for p in detail["phases"]]
    check("⑨ 阶段起止日期由「第 X-Y 天」换算",
          dates[0] == (TODAY.isoformat(), (TODAY + timedelta(days=6)).isoformat()),
          str(dates[0]))
    check("⑩ 总周期 30 天", detail["plan"]["total_days"] == 30, str(detail["plan"]))

    print("\n【三】进度计算与联动")
    check("⑪ 初始完成率 0%", detail["progress"]["rate"] == 0, str(detail["progress"]))
    check("⑫ 当前阶段为适应期", detail["current_phase"]["name"] == "适应期")
    check("⑬ 下一阶段为提升期", detail["next_phase"]["name"] == "提升期")
    first_tid = detail["phases"][0]["tasks"][0]["id"]
    row = workspace_service.get_todo(first_tid)
    workspace_service.update_todo(first_tid, row["content"], True, row["due"],
                                  row["priority"], pid, source="test")
    d2 = plan_service.plan_detail(pid)
    check("⑭ 完成 1 项后总进度 6%（1/16）", d2["progress"]["rate"] == 6, str(d2["progress"]))
    check("⑮ 阶段完成率同步 20%（1/5）", d2["phases"][0]["rate"] == 20,
          str(d2["phases"][0]["rate"]))

    print("\n【四】逾期识别")
    for i in range(3):
        tid = d2["phases"][1]["tasks"][i]["id"]
        r2 = workspace_service.get_todo(tid)
        workspace_service.update_todo(tid, r2["content"], False,
                                      (TODAY - timedelta(days=3)).isoformat(), 1, pid, source="test")
    d3 = plan_service.plan_detail(pid)
    check("⑯ 逾期任务被计数", d3["progress"]["overdue"] == 3, str(d3["progress"]))
    check("⑰ 逾期任务带 overdue 标记",
          sum(1 for p in d3["phases"] for t in p["tasks"] if t["overdue"]) == 3)

    print("\n【五】计划工具")
    ok, det = call("get_plan_details", {"project_id": pid})
    check("⑱ get_plan_details 返回三阶段", ok and len(det.get("phases") or []) == 3, str(det)[:200])
    check("⑲ 阶段内含目标任务", any("适应任务1" in t["title"]
                                   for t in det["phases"][0]["tasks"]))
    ok, prg = call("get_plan_progress", {"name": "运动"})
    check("⑳ get_plan_progress 按名称匹配", ok and prg["project_id"] == pid, str(prg)[:100])
    check("㉑ 进度数字与库内一致", prg["progress"]["done"] == 1 and prg["progress"]["total"] == 16,
          str(prg["progress"]))
    check("㉒ 含逾期建议", any(s["kind"] == "phase_overdue" for s in prg["suggestions"]),
          str([s["kind"] for s in prg["suggestions"]]))
    ok, tasks = call("get_phase_tasks", {"project_id": pid, "phase_name": "提升"})
    check("㉓ get_phase_tasks 按名称定位阶段", ok and tasks["phase"]["name"] == "提升期",
          str(tasks)[:100])
    check("㉔ 阶段任务数 6", ok and tasks["total"] == 6, str(tasks.get("total")))
    ok, undone = call("get_phase_tasks", {"project_id": pid, "phase_name": "提升", "done": 0})
    check("㉕ 未完成筛选生效（提升期 6 条全未完成）", ok and undone["total"] == 6, str(undone.get("total")))
    ok, bad = call("get_plan_progress", {"project_id": 9999})
    check("㉖ 不存在的项目给出人话错误", ok is False and "没有分阶段计划" in bad.get("error", ""),
          str(bad)[:100])
    ok, ambiguous = call("get_plan_progress", {})
    check("㉗ 缺参数时列出候选计划", ok is False and "现有计划" in ambiguous.get("error", ""),
          str(ambiguous)[:100])

    print("\n【六】建议规则")
    all_done = plan_service.plan_detail(pid)
    for p in all_done["phases"]:
        for t in p["tasks"]:
            row = workspace_service.get_todo(t["id"])
            if not row["done"]:
                workspace_service.update_todo(t["id"], row["content"], True, row["due"],
                                              row["priority"], pid, source="test")
    final = plan_service.progress_only(pid)
    check("㉘ 全部完成后完成率 100%", final["progress"]["rate"] == 100, str(final["progress"]))
    check("㉙ 全部完成后当前阶段为空", final["current_phase"] is None)
    check("㉚ 全部完成给出复盘建议",
          any(s["kind"] == "plan_done" for s in final["suggestions"]),
          str([s["kind"] for s in final["suggestions"]]))
    check("㉛ 已完成阶段状态为 done",
          all(p["status"] == "done" for p in final["phases"]))

    print("\n【七】老数据回填")
    legacy_pid, plain_pid = seed_legacy()
    reports = backfill._scan(0)
    rep = next(r for r in reports if r["project_id"] == legacy_pid)
    plain_rep = next(r for r in reports if r["project_id"] == plain_pid)
    check("㉜ 报告识别出 2 个阶段", len(rep["phases"]) == 2, str(rep["phases"]))
    check("㉝ 回填匹配 5/5 条", sum(p["count"] for p in rep["phases"]) == 5
          and not rep["unmatched"], str(rep["phases"]))
    check("㉞ 普通项目判定为不可回填", plain_rep["can_apply"] is False, str(plain_rep["reasons"]))
    check("㉟ 已有阶段的项目不会被重复回填",
          next(r for r in reports if r["project_id"] == pid)["can_apply"] is False)
    applied = backfill._apply(reports)
    check("㊱ 仅回填 1 个项目", applied == 1, str(applied))
    d_legacy = plan_service.plan_detail(legacy_pid)
    check("㊲ 回填后阶段数 2", d_legacy["plan"]["phase_count"] == 2)
    check("㊳ 回填后任务数 5 全部关联",
          sum(p["total"] for p in d_legacy["phases"]) == 5
          and conn.execute("SELECT COUNT(*) n FROM workspace.todos WHERE project_id=?"
                           " AND phase_id=0", (legacy_pid,)).fetchone()["n"] == 0)
    check("㊴ project_id 未被改写",
          conn.execute("SELECT COUNT(*) n FROM workspace.todos WHERE project_id=?",
                       (legacy_pid,)).fetchone()["n"] == 5)
    check("㊵ 任务挂载的阶段都属于同一项目",
          conn.execute("SELECT COUNT(*) n FROM workspace.todos t"
                       " LEFT JOIN workspace.plan_phases p ON p.id=t.phase_id"
                       " WHERE t.project_id=? AND (p.id IS NULL OR p.project_id<>?)",
                       (legacy_pid, legacy_pid)).fetchone()["n"] == 0)
    again = backfill._scan(0)
    check("㊶ 重复扫描不再产生可回填项",
          all(not r["can_apply"] for r in again if r["project_id"] == legacy_pid))

    print("\n【八】普通项目不受影响")
    check("㊷ 普通项目无阶段", plan_service.has_plan(plain_pid) is False)
    check("㊸ 普通项目详情返回 None", plan_service.plan_detail(plain_pid) is None)
    ok, plist = call("list_projects", {"limit": 50})
    check("㊹ 项目列表仍正常", ok and plist["total"] >= 3, str(plist.get("total")))
    check("㊺ 计划项目出现在计划清单",
          any(p["id"] == pid for p in plan_service.list_plan_projects()))

    print(f"\n{'=' * 46}\nPASS {passed} / FAIL {failed}\n{'=' * 46}")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
