"""P2.6 计划决策补强测试（自建临时库，不碰真实数据）。

覆盖：
- 七态状态机：proposed → accepted → executing → succeeded，中间态真实落库
- 非法流转：终态再 apply / reject / retry 一律被拒
- 部分成功：逐条执行、逐条记录，失败条目单列且不影响其他条目
- 重试：只重跑失败项，已成功条目不被重复执行
- 过期：超过 TTL 惰性置 expired，apply / reject 均拒绝
- 四种调整类型：reschedule / split / rebalance / reprioritize 的 diff 与落库结果
- 四类新风险：task_due_soon / task_stale / high_priority_backlog / load_spike
- 去重窗口：重复扫描不新增、窗口按类型取值、dismiss 后同窗口不复活

用法：.venv/Scripts/python.exe tests/test_p26_adjust.py
"""
import json
import os
import sys
import tempfile
from datetime import date, datetime, timedelta
from pathlib import Path

TMP = tempfile.mkdtemp(prefix="p26a-")
os.environ["DATABASE_DIR"] = TMP
os.environ.setdefault("AGENT_ALLOW_WRITE", "1")
os.environ.setdefault("AGENT_TOOL_ALLOWLIST", "")
os.environ.pop("PLAN_ADJUST_TTL_HOURS", None)

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from app.core.database import db                                  # noqa: E402
from app.scripts.migrate_v2 import run as migrate                 # noqa: E402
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


def q(sql, params=()):
    return db.conn().execute(sql, params).fetchall()


def one(sql, params=()):
    return db.conn().execute(sql, params).fetchone()


def build_plan(name="P2.6 测试计划", overdue_days=5, stall_days=10):
    """两阶段计划：适应期已超期且 3 条任务逾期，提升期正常。"""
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


def build_risk_plan(name="P2.6 风险计划"):
    """单一阶段 + 7 条未完成任务，同时触发四类新风险。"""
    conn = db.conn()
    conn.execute("BEGIN")
    proj = project_service.create_project(
        name=name, summary="x", status="building", visibility="private",
        uniquify_slug=True, source="test", commit=False)
    pid = proj["id"]
    plan_service.create_phases(pid, [
        {"name": "冲刺期", "objective": "赶进度", "deliverable": "全部完成",
         "start_date": (TODAY - timedelta(days=30)).isoformat(),
         "end_date": (TODAY + timedelta(days=20)).isoformat(), "sort_order": 0},
    ], commit=False)
    ph = plan_service.list_phases(pid)[0]
    hot_day = (TODAY + timedelta(days=2)).isoformat()
    ids = []
    for i in range(7):
        tid = workspace_service.create_todo(
            f"冲刺期｜积压任务{i + 1}", hot_day, 1 if i % 2 else 2,
            False, pid, source="test", commit=False)
        plan_service.link_todo(tid, ph["id"])
        ids.append(tid)
    # 造一条"挂了 20 天"的陈旧任务（created_at 直接改，模拟历史数据）
    conn.execute("UPDATE workspace.todos SET created_at = ? WHERE id = ?",
                 ((TODAY - timedelta(days=20)).isoformat() + " 09:00:00", ids[0]))
    conn.commit()
    return pid, ids, ph


def dues(pid):
    return {r["id"]: r["due"] for r in q(
        "SELECT id, due FROM workspace.todos WHERE project_id = ?", (pid,))}


def status_of(adj_id):
    row = one("SELECT status FROM workspace.plan_adjustments WHERE id = ?", (adj_id,))
    return row["status"] if row else ""


def main():
    migrate(quiet=True)
    db.init()
    conn = db.conn()

    print("\n【一】七态状态机：中间态真实落库")
    pid, _, _ = build_plan("状态机")
    adj = adjust.build_proposal(pid)["adjustment_id"]
    check("① 新提案状态为 proposed", status_of(adj) == "proposed")
    adjust._transition(conn, adj, ("proposed",), "accepted"); conn.commit()
    check("② 可推进到 accepted 并持久化", status_of(adj) == "accepted")
    adjust._transition(conn, adj, ("accepted",), "executing"); conn.commit()
    check("③ 可推进到 executing 并持久化", status_of(adj) == "executing")
    try:
        adjust.apply_proposal(pid, adj, USER)
        check("④ 中间态（executing）不可再 apply", False, "未拦截")
    except ValueError as exc:
        check("④ 中间态（executing）不可再 apply", "非法状态流转" in str(exc) or "只有" in str(exc),
              str(exc)[:80])
    adjust._transition(conn, adj, ("executing",), "succeeded"); conn.commit()
    check("⑤ 可推进到终态 succeeded", status_of(adj) == "succeeded")
    try:
        adjust._transition(conn, adj, ("succeeded",), "executing")
        check("⑥ 终态不可回流", False, "未拦截")
    except ValueError:
        check("⑥ 终态不可回流", True)

    print("\n【二】全部成功：逐条执行 + 终态与运行记录")
    pid2, _, _ = build_plan("全成功")
    res2 = adjust.build_proposal(pid2)
    out2 = adjust.apply_proposal(pid2, res2["adjustment_id"], USER)
    check("⑦ 全部成功 → succeeded", out2["status"] == "succeeded" and out2["ok"] is True,
          str(out2)[:120])
    check("⑧ 成功计数与 diff 一致",
          out2["counts"]["total"] == 4 and out2["counts"]["ok"] == 4,
          str(out2["counts"]))
    check("⑨ applied 兼容字段正确",
          out2["applied"] == {"todos": 3, "phases": 1}, str(out2["applied"]))
    row = one("SELECT status, applied_at, payload_json FROM workspace.plan_adjustments"
              " WHERE id = ?", (res2["adjustment_id"],))
    check("⑩ applied_at 已写入", (row["applied_at"] or "") != "")
    run = json.loads(row["payload_json"]).get("_run") or {}
    check("⑪ payload._run 记录逐条结果",
          len(run.get("items") or []) == 4 and run["items"][0]["ok"] is True,
          str(run)[:120])
    check("⑫ _run 含 error/at/items 三键",
          all(k in run for k in ("error", "at", "items")))
    try:
        adjust.apply_proposal(pid2, res2["adjustment_id"], USER)
        check("⑬ 终态再次 apply 被拒", False, "未拦截")
    except ValueError:
        check("⑬ 终态再次 apply 被拒", True)
    try:
        adjust.reject_proposal(pid2, res2["adjustment_id"], USER)
        check("⑭ 终态 reject 被拒", False, "未拦截")
    except ValueError:
        check("⑭ 终态 reject 被拒", True)
    try:
        adjust.retry_proposal(pid2, res2["adjustment_id"], USER)
        check("⑮ 无失败项时 retry 被拒", False, "未拦截")
    except ValueError:
        check("⑮ 无失败项时 retry 被拒", True)

    print("\n【三】部分成功：单条失败不拖累其他条目")
    pid3, _, _ = build_plan("部分成功")
    res3 = adjust.build_proposal(pid3)
    first = res3["diff"]["todos"][0]
    broke_id, orig_due = first["id"], first["before"]["due"]
    conn.execute("UPDATE workspace.todos SET due = '2099-01-01' WHERE id = ?", (broke_id,))
    conn.commit()
    out3 = adjust.apply_proposal(pid3, res3["adjustment_id"], USER)
    check("⑯ 有成功有失败 → partial", out3["status"] == "partial", str(out3)[:120])
    check("⑰ 计数为 3 成功 1 失败",
          out3["counts"]["ok"] == 3 and out3["counts"]["failed"] == 1, str(out3["counts"]))
    check("⑱ 失败清单指向被外部修改的条目",
          len(out3["failed"]) == 1 and out3["failed"][0]["id"] == broke_id,
          str(out3["failed"])[:120])
    check("⑲ 失败原因可读（说明被改成什么）",
          "已被改为" in out3["failed"][0]["error"], out3["failed"][0]["error"][:60])
    others = [t for t in res3["diff"]["todos"] if t["id"] != broke_id]
    applied_ok = all(dues(pid3)[t["id"]] == t["after"]["due"] for t in others)
    check("⑳ 其余条目照常生效（未整笔回滚）", applied_ok, str(dues(pid3)))
    check("㉑ 失败条目保持原值（未被覆盖）", dues(pid3)[broke_id] == "2099-01-01",
          dues(pid3)[broke_id])
    detail = adjust.get_adjustment(pid3, res3["adjustment_id"])
    check("㉒ 详情返回 failed_items", len(detail["failed_items"]) == 1)
    check("㉓ 详情标记 can_retry", detail["can_retry"] is True and detail["can_apply"] is False,
          f"{detail['can_retry']}/{detail['can_apply']}")

    print("\n【四】重试：只重跑失败项")
    before_retry = dues(pid3)
    conn.execute("UPDATE workspace.todos SET due = ? WHERE id = ?", (orig_due, broke_id))
    conn.commit()
    before_retry = dues(pid3)
    out4 = adjust.retry_proposal(pid3, res3["adjustment_id"], USER)
    check("㉔ 冲突消除后重试 → succeeded", out4["status"] == "succeeded", str(out4)[:120])
    check("㉕ 只重试了 1 条失败项", out4["retried"] == 1, str(out4.get("retried")))
    check("㉖ 合并后全部成功",
          out4["counts"]["ok"] == 4 and out4["counts"]["failed"] == 0, str(out4["counts"]))
    check("㉗ 已成功条目未被执行第二次",
          all(dues(pid3)[t["id"]] == t["after"]["due"] for t in others))
    check("㉘ 失败条目此时已按提案改期",
          dues(pid3)[broke_id] == first["after"]["due"],
          f"{dues(pid3)[broke_id]} vs {first['after']['due']}")
    run2 = adjust.get_adjustment(pid3, res3["adjustment_id"])["run"]
    check("㉙ 运行记录标注 attempt=2", int(run2.get("attempt") or 0) == 2, str(run2.get("attempt")))
    check("㉚ 重试不再保留失败项", not adjust.get_adjustment(
        pid3, res3["adjustment_id"])["failed_items"])

    print("\n【五】过期：惰性置 expired 并拒绝执行")
    pid4, _, _ = build_plan("过期")
    adj4 = adjust.build_proposal(pid4)["adjustment_id"]
    stale_stamp = (datetime.now() - timedelta(hours=25)).strftime("%Y-%m-%d %H:%M:%S")
    conn.execute("UPDATE workspace.plan_adjustments SET created_at = ? WHERE id = ?",
                 (stale_stamp, adj4))
    conn.commit()
    try:
        adjust.apply_proposal(pid4, adj4, USER)
        check("㉛ 超过 TTL 的提案拒绝应用", False, "未拒绝")
    except ValueError as exc:
        check("㉛ 超过 TTL 的提案拒绝应用", "过期" in str(exc), str(exc)[:80])
    check("㉜ 过期后状态置 expired", status_of(adj4) == "expired")
    try:
        adjust.apply_proposal(pid4, adj4, USER)
        check("㉝ expired 不可再次应用", False, "未拦截")
    except ValueError:
        check("㉝ expired 不可再次应用", True)
    try:
        adjust.reject_proposal(pid4, adj4, USER)
        check("㉞ expired 不可拒绝", False, "未拦截")
    except ValueError:
        check("㉞ expired 不可拒绝", True)
    adj4b = adjust.build_proposal(pid4)["adjustment_id"]
    conn.execute("UPDATE workspace.plan_adjustments SET created_at = ? WHERE id = ?",
                 (stale_stamp, adj4b))
    conn.commit()
    listed = adjust.list_adjustments(pid4, "", 10)
    expired = [x for x in listed if x["id"] == adj4b]
    check("㉟ 列表查询也会惰性置过期",
          bool(expired) and expired[0]["status"] == "expired", str(listed)[:120])
    check("㊱ 过期提案 can_apply 为 False", bool(expired) and expired[0]["can_apply"] is False)

    print("\n【六】新调整类型：split")
    pid5, _, phs5 = build_plan("拆分")
    big = workspace_service.create_todo(
        "适应期｜完成整套网络搭建实操练习并复盘",
        (TODAY - timedelta(days=3)).isoformat(), 1, False, pid5, source="test")
    plan_service.link_todo(big, phs5[0]["id"])
    res5 = adjust.build_proposal(pid5, "split", task_id=big)
    item5 = res5["diff"]["todos"][0]
    check("㊲ split 提案 kind 正确", res5["kind"] == "split")
    check("㊳ split diff 标记 action=split", item5["action"] == "split")
    children = item5["after"]["children"]
    check("㊴ 长标题拆成 3 条子任务", len(children) == 3, str(len(children)))
    check("㊵ 子任务日期递增且不早于明天",
          [c["due"] for c in children] == sorted({c["due"] for c in children})
          and all(c["due"] > TODAY.isoformat() for c in children), str(children))
    out5 = adjust.apply_proposal(pid5, res5["adjustment_id"], USER)
    check("㊶ split 应用成功", out5["status"] == "succeeded", str(out5)[:100])
    check("㊷ 原任务已被子任务取代（不残留）",
          one("SELECT COUNT(*) n FROM workspace.todos WHERE id = ?", (big,))["n"] == 0)
    kids = q("SELECT id, content, phase_id, project_id FROM workspace.todos"
             " WHERE project_id = ? AND content LIKE '%（%/3）%'", (pid5,))
    check("㊸ 子任务落库 3 条", len(kids) == 3, str(len(kids)))
    check("㊹ 子任务继承项目与阶段",
          all(k["project_id"] == pid5 and k["phase_id"] == phs5[0]["id"] for k in kids),
          str(kids)[:120])

    print("\n【七】新调整类型：rebalance")
    pid6, _, _ = build_plan("重排")
    count_before = one("SELECT COUNT(*) n FROM workspace.todos WHERE project_id = ?", (pid6,))["n"]
    res6 = adjust.build_proposal(pid6, "rebalance")
    plan6 = analysis.analyze_gaps(pid6)["plan"]
    items6 = res6["diff"]["todos"]
    check("㊺ rebalance 列出全部需要改期的条目（原地不动的跳过）",
          3 <= len(items6) <= 5, str(len(items6)))
    check("㊻ 每条都改期且不超过计划结束日",
          all(t["after"]["due"] != t["before"]["due"] and t["after"]["due"] <= plan6["end_date"]
              for t in items6), str(items6)[:160])
    check("㊼ 新日期都不早于今天",
          all(t["after"]["due"] >= TODAY.isoformat() for t in items6))
    out6 = adjust.apply_proposal(pid6, res6["adjustment_id"], USER)
    check("㊽ rebalance 应用成功", out6["status"] == "succeeded", str(out6)[:100])
    count_after = one("SELECT COUNT(*) n FROM workspace.todos WHERE project_id = ?", (pid6,))["n"]
    check("㊾ 任务总数不变（只改日期）", count_after == count_before,
          f"{count_before}→{count_after}")
    check("㊿ 最晚截止日落在计划结束日", max(dues(pid6).values()) == plan6["end_date"],
          max(dues(pid6).values()))

    print("\n【八】新调整类型：reprioritize")
    pid7, _, _ = build_plan("优先级")
    dues7 = dues(pid7)
    res7 = adjust.build_proposal(pid7, "reprioritize")
    items7 = res7["diff"]["todos"]
    check("51 每条只改 priority", all(
        set(t["before"].keys()) == {"priority"} and set(t["after"].keys()) == {"priority"}
        for t in items7), str(items7)[:120])
    check("52 优先级取值合法",
          all(t["after"]["priority"] in (0, 1, 2) for t in items7))
    check("53 到期最早的拿到最高优先级", items7[0]["after"]["priority"] == 2,
          str(items7[0]))
    out7 = adjust.apply_proposal(pid7, res7["adjustment_id"], USER)
    check("54 reprioritize 应用成功", out7["status"] == "succeeded", str(out7)[:100])
    ok_prio = all(
        one("SELECT priority FROM workspace.todos WHERE id = ?", (t["id"],))["priority"]
        == t["after"]["priority"] for t in items7)
    check("55 优先级已按 diff 落库", ok_prio)
    check("56 日期完全未变", dues(pid7) == dues7, str(dues(pid7)))
    try:
        adjust.build_proposal(pid7, "reprioritize")
        check("57 顺序已符合时拒绝生成空提案", False, "未拒绝")
    except ValueError as exc:
        check("57 顺序已符合时拒绝生成空提案", "无需调整" in str(exc), str(exc)[:60])

    print("\n【九】四类新风险识别")
    pid8, _, _ = build_risk_plan()
    data8 = analysis.analyze_gaps(pid8)
    kinds8 = {g["kind"] for g in data8["gaps"]}
    check("58 识别 task_due_soon", "task_due_soon" in kinds8, str(kinds8))
    check("59 识别 task_stale", "task_stale" in kinds8, str(kinds8))
    check("60 识别 high_priority_backlog", "high_priority_backlog" in kinds8, str(kinds8))
    check("61 识别 load_spike", "load_spike" in kinds8, str(kinds8))
    g = {x["kind"]: x for x in data8["gaps"]}
    check("62 due_soon 数字正确（7 项、最近 2 天）",
          g["task_due_soon"]["evidence"]["count"] == 7
          and g["task_due_soon"]["evidence"]["min_days"] == 2,
          str(g["task_due_soon"]["evidence"]))
    check("63 stale 记录挂起天数",
          g["task_stale"]["evidence"]["max_age_days"] >= 20,
          str(g["task_stale"]["evidence"]))
    check("64 backlog 数字正确（≥5）",
          g["high_priority_backlog"]["evidence"]["count"] == 7,
          str(g["high_priority_backlog"]["evidence"]))
    hot = (TODAY + timedelta(days=2)).isoformat()
    check("65 load_spike 指向具体日期",
          g["load_spike"]["evidence"]["date"] == hot
          and g["load_spike"]["evidence"]["count"] == 7,
          str(g["load_spike"]["evidence"]))
    new_kinds = ("task_due_soon", "task_stale", "high_priority_backlog", "load_spike")
    check("66 新 gap 均带 detail 与 evidence",
          all(g[k].get("detail") and g[k].get("evidence") for k in new_kinds))
    check("67 汇总字段同步新指标",
          data8["summary"]["due_soon_tasks"] == 7
          and data8["summary"]["load_peak"] == 7,
          str(data8["summary"]))
    clean, _, _ = build_plan("无风险")
    for tid in [r["id"] for r in q(
            "SELECT id FROM workspace.todos WHERE project_id = ?", (clean,))]:
        row = workspace_service.get_todo(tid)
        workspace_service.update_todo(tid, row["content"], True, TODAY.isoformat(),
                                      row["priority"], clean, source="test")
    kinds_clean = {x["kind"] for x in (analysis.analyze_gaps(clean)["gaps"] or [])}
    check("68 全部完成时不误报新风险",
          not (set(new_kinds) & kinds_clean), str(kinds_clean))

    print("\n【十】去重窗口")
    s1 = alerts.scan(pid8)
    check("69 首次扫描写入新提醒", s1["created"] >= 4, str(s1))
    s2 = alerts.scan(pid8)
    check("70 重复扫描不新增", s2["created"] == 0 and s2["skipped"] >= 4, str(s2))
    keys = {r["kind"]: r["dedup_key"] for r in q(
        "SELECT kind, dedup_key FROM workspace.plan_alerts WHERE project_id = ?", (pid8,))}
    iso = TODAY.isocalendar()
    week = f"{iso[0]}W{iso[1]:02d}"
    check("71 load_spike 窗口带具体日期",
          keys.get("load_spike", "").endswith(f"day{hot}"), keys.get("load_spike", ""))
    check("72 陈旧任务按周去重",
          keys.get("task_stale", "").endswith(week), keys.get("task_stale", ""))
    check("73 临近到期按天去重",
          keys.get("task_due_soon", "").endswith(TODAY.isoformat()),
          keys.get("task_due_soon", ""))
    check("74 重要积压按周去重",
          keys.get("high_priority_backlog", "").endswith(week),
          keys.get("high_priority_backlog", ""))
    first_alert = alerts.list_alerts(pid8)["items"][0]
    alerts.dismiss(first_alert["id"])
    s3 = alerts.scan(pid8)
    check("75 dismiss 后同窗口不复活", s3["created"] == 0, str(s3))

    print(f"\n===== 通过 {passed} / 失败 {failed} =====")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
