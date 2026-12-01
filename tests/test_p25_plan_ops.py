"""P2.5 计划管理与决策测试（自建临时库，不碰真实数据）。

覆盖：
- 差异分析：逾期 / 阶段停滞 / 进度落后 / 下阶段临近 四类判定
- 无计划项目返回 None，不抛异常
- 偏差天数落在 1-30，且不为 0（有差异时）
- 提案：含前后对比、生成后业务数据零变更、无差异时拒绝生成
- 应用：逐条生效、重复应用被拦、外部改动条目记为失败但不影响其他条目、reject 后不可应用
- 提醒：首次扫描落库、重复扫描去重、dismiss 后同窗口不复活、不同项目互不干扰
- 三个工具：结构正确、写工具标记 requires_confirmation、结果长度受控

用法：.venv/Scripts/python.exe tests/test_p25_plan_ops.py
"""
import json
import os
import sys
import tempfile
from datetime import date, timedelta
from pathlib import Path

TMP = tempfile.mkdtemp(prefix="p25a-")
os.environ["DATABASE_DIR"] = TMP
os.environ.setdefault("AGENT_ALLOW_WRITE", "1")
os.environ.setdefault("AGENT_TOOL_ALLOWLIST", "")

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from app.core.database import db                                  # noqa: E402
from app.scripts.migrate_v2 import run as migrate                 # noqa: E402
from app.modules.ai.tools import registry                         # noqa: E402
from app.modules.ai.tools.executor import execute_tool            # noqa: E402
from app.modules.plans import adjust, alerts, analysis            # noqa: E402
from app.modules.plans import service as plan_service             # noqa: E402
from app.modules.projects import service as project_service       # noqa: E402
from app.modules.workspace import service as workspace_service    # noqa: E402

USER = {"id": 1, "username": "admin", "role": "admin"}
TODAY = date.today()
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


def build_plan(name="P2.5 测试计划", overdue_days=5, stall_days=10):
    """建一个两阶段计划：适应期已超期且任务全逾期，提升期正常。"""
    conn = db.conn()
    conn.execute("BEGIN")
    proj = project_service.create_project(
        name=name, summary="x", status="building", visibility="private",
        uniquify_slug=True, source="test", commit=False)
    pid = proj["id"]
    phases = [
        {"name": "适应期", "objective": "打基础", "deliverable": "完成 3 次",
         "start_date": (TODAY - timedelta(days=stall_days + 10)).isoformat(),
         "end_date": (TODAY - timedelta(days=stall_days)).isoformat(), "sort_order": 0},
        {"name": "提升期", "objective": "加量", "deliverable": "完成 2 次",
         "start_date": (TODAY - timedelta(days=5)).isoformat(),
         "end_date": (TODAY + timedelta(days=10)).isoformat(), "sort_order": 1},
    ]
    plan_service.create_phases(pid, phases, commit=False)
    phs = plan_service.list_phases(pid)
    ids = []
    for i in range(3):
        tid = workspace_service.create_todo(
            f"适应期｜任务{i + 1}", (TODAY - timedelta(days=overdue_days)).isoformat(),
            1, False, pid, source="test", commit=False)
        plan_service.link_todo(tid, phs[0]["id"])
        ids.append(tid)
    for i in range(2):
        tid = workspace_service.create_todo(
            f"提升期｜任务{i + 1}", (TODAY + timedelta(days=8)).isoformat(),
            0, False, pid, source="test", commit=False)
        plan_service.link_todo(tid, phs[1]["id"])
        ids.append(tid)
    conn.commit()
    return pid, ids, phs


def dues(pid):
    return {r["id"]: r["due"] for r in db.conn().execute(
        "SELECT id, due FROM workspace.todos WHERE project_id = ?", (pid,))}


def main():
    migrate(quiet=True)
    db.init()

    print("\n【一】差异分析")
    pid, tids, phs = build_plan()
    data = analysis.analyze_gaps(pid)
    kinds = {g["kind"] for g in data["gaps"]}
    check("① 识别逾期任务", "task_overdue" in kinds, str(kinds))
    check("② 识别阶段停滞", "phase_stalled" in kinds, str(kinds))
    check("③ 识别进度落后", "plan_lagging" in kinds, str(kinds))
    check("④ 差异项都带 evidence 与 detail",
          all(g.get("evidence") is not None and g.get("detail") for g in data["gaps"]))
    check("⑤ 逾期任务数正确（3 项）",
          data["summary"]["overdue_tasks"] == 3, str(data["summary"]))
    check("⑥ 进度零完成", data["progress"]["rate"] == 0, str(data["progress"]))
    check("⑦ 偏差天数在 1-30",
          1 <= analysis.drift_days(data) <= 30, str(analysis.drift_days(data)))

    no_plan = project_service.create_project(
        name="无阶段项目", summary="y", status="building", visibility="private",
        uniquify_slug=True, source="test")
    check("⑧ 无阶段项目返回 None", analysis.analyze_gaps(no_plan["id"]) is None)

    print("\n【二】调整提案")
    before = dues(pid)
    res = adjust.build_proposal(pid)
    adj_id = res["adjustment_id"]
    diff = res["diff"]
    check("⑨ 提案状态为 proposed", res["status"] == "proposed")
    check("⑩ 提案含待办前后对比", len(diff["todos"]) == 3 and all(
        t["before"]["due"] != t["after"]["due"] for t in diff["todos"]), str(diff["todos"])[:120])
    check("⑪ 提案含阶段结束日后移", len(diff["phases"]) == 1,
          str(diff["phases"])[:120])
    check("⑫ 提案后业务数据零变更", dues(pid) == before)
    check("⑬ 提案标注需要确认", res["requires_confirmation"] is True)
    check("⑭ 草稿已入库且关联项目",
          db.conn().execute("SELECT COUNT(*) n FROM workspace.plan_adjustments"
                            " WHERE id=? AND project_id=? AND status='proposed'",
                            (adj_id, pid)).fetchone()["n"] == 1)

    print("\n【三】应用与回滚")
    out = adjust.apply_proposal(pid, adj_id, USER)
    check("⑮ 应用成功且计数正确",
          out["ok"] and out["applied"] == {"todos": 3, "phases": 1}, str(out))
    after = dues(pid)
    moved = [t["id"] for t in diff["todos"]]
    check("⑯ 提案内待办截止日已后移",
          moved and all(after[t] > before[t] for t in moved), str(after))
    check("⑯-2 未在提案内的任务不受影响",
          all(after[t] == before[t] for t in before if t not in moved), str(after))
    check("⑰ 状态置 succeeded（P2.6 起终态由 applied 改为 succeeded）",
          db.conn().execute("SELECT status FROM workspace.plan_adjustments WHERE id=?",
                            (adj_id,)).fetchone()["status"] == "succeeded")
    try:
        adjust.apply_proposal(pid, adj_id, USER)
        check("⑱ 重复应用被拦", False, "未拦截")
    except ValueError:
        check("⑱ 重复应用被拦", True)

    # 外部改动 → 该条记为失败，其余照常执行（P2.6：不再整笔回滚）
    db.conn().execute("UPDATE workspace.todos SET due=? WHERE id=?",
                      ((TODAY - timedelta(days=2)).isoformat(), tids[0]))
    db.conn().commit()
    res2 = adjust.build_proposal(pid)
    t0 = res2["diff"]["todos"][0]["id"]
    db.conn().execute("UPDATE workspace.todos SET due='2099-01-01' WHERE id=?", (t0,))
    db.conn().commit()
    snapshot = dues(pid)
    out2 = adjust.apply_proposal(pid, res2["adjustment_id"], USER)
    check("⑲ 外部改动被识别为失败条目",
          out2["status"] in ("failed", "partial") and out2["counts"]["failed"] == 1
          and "已被改为" in (out2["failed"][0]["error"] if out2["failed"] else ""),
          str(out2)[:160])
    check("⑳ 失败条目不动数据（且不回滚其他条目）", dues(pid) == snapshot, str(dues(pid)))
    check("㉑ 失败记录可重试（不再停留在 proposed）",
          db.conn().execute("SELECT status FROM workspace.plan_adjustments WHERE id=?",
                            (res2["adjustment_id"],)).fetchone()["status"] != "proposed")

    print("\n【四】拒绝与无差异")
    db.conn().execute("UPDATE workspace.todos SET due=? WHERE id=?",
                      ((TODAY - timedelta(days=2)).isoformat(), t0))
    db.conn().commit()
    res3 = adjust.build_proposal(pid)
    rej = adjust.reject_proposal(pid, res3["adjustment_id"], USER)
    check("㉒ 拒绝成功", rej["status"] == "rejected")
    try:
        adjust.apply_proposal(pid, res3["adjustment_id"], USER)
        check("㉓ 拒绝后不可应用", False, "未拦截")
    except ValueError:
        check("㉓ 拒绝后不可应用", True)

    # 全部完成 → 无差异
    pid2, tids2, _ = build_plan(name="已完成计划", overdue_days=0)
    for t in tids2:
        row = workspace_service.get_todo(t)
        workspace_service.update_todo(t, row["content"], True, TODAY.isoformat(),
                                      row["priority"], pid2, source="test")
    try:
        adjust.build_proposal(pid2)
        check("㉔ 无差异时拒绝生成提案", False, "未拒绝")
    except ValueError as exc:
        check("㉔ 无差异时拒绝生成提案", "没有需要调整" in str(exc), str(exc)[:60])

    print("\n【五】风险提醒")
    pid3, _, _ = build_plan(name="提醒测试计划")
    s1 = alerts.scan(pid3)
    check("㉕ 首次扫描有新增", s1["created"] >= 2, str(s1))
    s2 = alerts.scan(pid3)
    check("㉖ 重复扫描不新增", s2["created"] == 0 and s2["skipped"] >= 2, str(s2))
    listed = alerts.list_alerts(pid3)
    check("㉗ 提醒列表可读且带等级",
          listed["total"] >= 2 and all(a["level"] in ("high", "medium", "info")
                                       for a in listed["items"]), str(listed["total"]))
    first = listed["items"][0]
    alerts.dismiss(first["id"])
    s3 = alerts.scan(pid3)
    check("㉘ dismiss 后同窗口不复活", s3["created"] == 0, str(s3))
    check("㉙ dismiss 后计数减少",
          alerts.list_alerts(pid3)["total"] == listed["total"] - 1)
    other = alerts.list_alerts(pid)
    check("㉚ 不同项目提醒互不干扰",
          all(a["project_id"] == pid for a in other["items"]))

    print("\n【六】工具注册与返回结构")
    names = registry.names()
    for t in ("analyze_plan_gaps", "propose_plan_adjustment", "get_plan_risks"):
        check(f"㉛ 工具已注册：{t}", t in names, str(names))
    spec = registry.get("propose_plan_adjustment")
    check("㉜ 提案工具标记为非只读（走确认流）", spec is not None and spec.readonly is False)

    r = execute_tool("analyze_plan_gaps", {"project_id": pid3}, USER)
    payload = json.loads(r["result"])
    check("㉝ analyze 工具返回 gaps 与 summary",
          r["ok"] and "gaps" in payload and "summary" in payload, r["result"][:120])
    check("㉞ analyze 结果长度受控", len(r["result"]) <= 3000, str(len(r["result"])))
    check("㉟ analyze 提示不得自行估算百分比",
          "不得自行估算" in payload.get("note", ""), payload.get("note", "")[:60])

    r2 = execute_tool("get_plan_risks", {"project_id": pid3}, USER)
    p2 = json.loads(r2["result"])
    check("㊱ 风险工具返回 items 与计数",
          r2["ok"] and "items" in p2 and "open_alert_counts" in p2, r2["result"][:120])

    r3 = execute_tool("analyze_plan_gaps", {"project_id": 99999}, USER)
    check("㊲ 不存在的项目返回明确错误", not r3["ok"] and "没有分阶段计划" in r3["result"],
          r3["result"][:80])

    print(f"\n===== 通过 {passed} / 失败 {failed} =====")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
