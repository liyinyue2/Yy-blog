"""P2.1 学习计划能力：结构化计划参数校验 / handler 执行 / 预览结构（进程内，自建临时库，不依赖模型）。

用法：.venv/Scripts/python.exe tests/test_p21_plan.py
"""
import json
import os
import sys
import tempfile
from pathlib import Path

TMP = tempfile.mkdtemp(prefix="p21-")
os.environ["DATABASE_DIR"] = TMP

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from pydantic import ValidationError                              # noqa: E402
from app.core.database import db                                   # noqa: E402
from app.scripts.migrate_v2 import run as migrate                 # noqa: E402
from app.modules.ai.actions import preview_ops                    # noqa: E402
from app.modules.ai.tools.impl_write import (                     # noqa: E402
    CreateLearningPlanArgs, _create_learning_plan,
)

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


GOOD = {
    "plan_name": "30天网络运维学习计划",
    "goal": "掌握 Linux 网络服务配置、网络故障排查和基础网络安全",
    "total_days": 30,
    "phases": [
        {"name": "阶段一：Linux网络服务配置", "days": "第1-12天",
         "objective": "掌握常用网络服务搭建", "deliverable": "独立搭建DHCP/DNS/NFS",
         "tasks": [
             {"title": "搭建实验环境", "due": "2026-12-03", "priority": 2},
             {"title": "配置DHCP与DNS", "due": "2026-12-09", "priority": 1},
         ]},
        {"name": "阶段二：网络故障排查", "days": "第13-24天",
         "objective": "掌握故障定位方法", "deliverable": "能定位常见网络故障",
         "tasks": [{"title": "学习抓包分析", "due": "2026-12-18", "priority": 1}]},
    ],
}


def main():
    db.init()
    migrate(quiet=True)
    print(f"P2.1 计划测试（临时库 {TMP}）")

    # ---------- 参数校验 ----------
    m = CreateLearningPlanArgs.model_validate(GOOD)
    check("① 合法参数通过校验", m.total_days == 30)

    try:
        CreateLearningPlanArgs.model_validate({"plan_name": "x"})
        check("② 缺 phases 被拒绝", False)
    except ValidationError:
        check("② 缺 phases 被拒绝", True)

    bad_phase = dict(GOOD, phases=[{"name": "阶段", "tasks": []}])
    try:
        CreateLearningPlanArgs.model_validate(bad_phase)
        check("③ 阶段无任务被拒绝", False)
    except ValidationError:
        check("③ 阶段无任务被拒绝", True)

    bad_due = json.loads(json.dumps(GOOD))
    bad_due["phases"][0]["tasks"][0]["due"] = "明天"
    try:
        CreateLearningPlanArgs.model_validate(bad_due)
        check("④ 非法截止日期被拒绝", False)
    except ValidationError:
        check("④ 非法截止日期被拒绝", True)

    # ---------- handler 执行 ----------
    result = _create_learning_plan(CreateLearningPlanArgs.model_validate(GOOD))
    check("⑤ handler ok", result.get("ok") is True, str(result)[:200])
    pid = result.get("project", {}).get("id")
    check("⑥ 返回项目 id", isinstance(pid, int) and pid > 0, str(pid))
    task_ids = result.get("task_ids", [])
    check("⑦ 任务数 = 3", result.get("task_count") == 3 and len(task_ids) == 3,
          f"count={result.get('task_count')} ids={len(task_ids)}")

    # 数据库落库核对
    conn = db.conn()
    proj_count = conn.execute("SELECT COUNT(*) FROM projects").fetchone()[0]
    todo_count = conn.execute("SELECT COUNT(*) FROM workspace.todos").fetchone()[0]
    check("⑧ 项目落库 1 条", proj_count == 1, str(proj_count))
    check("⑨ 待办落库 3 条且关联项目",
          todo_count == 3 and
          conn.execute("SELECT COUNT(*) FROM workspace.todos WHERE project_id = ?",
                       (pid,)).fetchone()[0] == 3, str(todo_count))
    prefixed = conn.execute(
        "SELECT COUNT(*) FROM workspace.todos WHERE content LIKE '%阶段一%'").fetchone()[0]
    check("⑩ 落库内容带阶段前缀", prefixed == 2, str(prefixed))
    bad_due = conn.execute(
        "SELECT COUNT(*) FROM workspace.todos WHERE due is not null AND due != ''"
        " AND due NOT GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]'").fetchone()[0]
    check("⑪ 落库截止日期合法", bad_due == 0, str(bad_due))

    # ---------- 预览结构 ----------
    ops = preview_ops("create_learning_plan", GOOD)
    types = [o["type"] for o in ops]
    check("⑫ 预览含项目/目标/周期/阶段/任务",
          "create_project" in types and "plan_goal" in types and "plan_meta" in types
          and "plan_phase" in types and "create_todo" in types, str(types))
    # 预览不得含"英语"
    flat = json.dumps(ops, ensure_ascii=False)
    check("⑬ 预览不含无关任务", "英语" not in flat, flat[:200])

    print(f"\n结果：{passed} 通过 / {failed} 失败")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
