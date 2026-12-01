"""计划调整提案与应用（P2.5）。

两段式，绝不"AI 说完就改库"：

1. `build_proposal()` 只往 `workspace.plan_adjustments` 写一条 `status='proposed'` 草稿，
   业务表（todos / plan_phases）零变更；
2. `apply_proposal()` 才在**单个事务**内执行变更，且逐条校验 `before` 是否仍等于库中当前值
   —— 用户在确认页停留期间数据若被其他操作改过，整笔回滚，要求重新生成提案。
   这条校验是可回滚性的关键：没有它，diff 展示的和实际改的会不一致。

第一批只支持"顺延"（reschedule）：把逾期任务的截止日、停滞阶段的结束日按偏差天数后移。
不做删除任务、不做跨阶段搬移——那类改动的可解释性差，留到有人工预览的版本再做。
"""
import json
from datetime import date, timedelta

from app.core.audit import audit_log
from app.core.database import db
from app.modules.plans import analysis

ADJUST_KINDS = ("reschedule",)
MAX_SHIFT_DAYS = 30      # 一次最多后移 30 天，防止把计划推到不可信的远期
MAX_ITEMS = 60           # 单个提案最多改动的条目数，超出则只处理最紧急的


def _parse(day: str) -> date | None:
    try:
        return date.fromisoformat((day or "").strip())
    except (TypeError, ValueError):
        return None


def _shift(day: str, days: int, floor: date | None = None) -> str:
    """把日期后移 days 天；floor 用于保证顺延后不早于某个基准日。"""
    base = _parse(day)
    if base is None:
        return ""
    moved = base + timedelta(days=int(days))
    if floor is not None and moved < floor:
        moved = floor
    return moved.isoformat()


def _reason_text(analysis_data: dict, drift: int) -> str:
    parts = []
    for g in analysis_data.get("gaps") or []:
        if g["kind"] == "task_overdue":
            parts.append(f"{g['evidence']['count']} 项任务逾期（最久 {g['evidence']['max_days']} 天）")
        elif g["kind"] == "phase_stalled":
            parts.append(f"阶段「{g['evidence'].get('phase_id')}」已超期 {g['evidence']['stall_days']} 天")
        elif g["kind"] == "plan_lagging":
            parts.append(f"时间进度领先完成率 {g['evidence']['lag_points']} 个百分点")
        elif g["kind"] == "next_phase_soon":
            parts.append(f"下一阶段 {g['evidence']['days_to_start']} 天后开始")
    head = "；".join(parts[:4]) or "计划存在偏差"
    return f"{head}。建议整体顺延 {drift} 天。"


def build_proposal(project_id: int, kind: str = "reschedule",
                   shift_days: int = 0) -> dict:
    """生成调整提案（只写草稿）。返回 {adjustment_id, diff, summary}。"""
    if kind not in ADJUST_KINDS:
        raise ValueError(f"暂不支持 kind={kind}，可选：{'/'.join(ADJUST_KINDS)}")

    data = analysis.analyze_gaps(int(project_id))
    if data is None:
        raise ValueError(f"项目 {project_id} 没有分阶段计划")
    if not data["gaps"]:
        # 无差异不产出空提案：避免"确认了个寂寞"
        raise ValueError("当前计划与预期一致，没有需要调整的差异")

    drift = int(shift_days or 0) or analysis.drift_days(data)
    drift = max(1, min(MAX_SHIFT_DAYS, drift))
    today = date.today()
    floor = today + timedelta(days=1)     # 顺延后至少排到明天，否则等于没改

    todo_items: list[dict] = []
    for t in analysis.list_tasks(int(project_id)):
        if t["done"] or not t["due"] or t["overdue_days"] <= 0:
            continue
        after = _shift(t["due"], drift, floor)
        if not after or after == t["due"]:
            continue
        todo_items.append({
            "id": t["id"], "title": t["title"], "phase": t["phase_name"],
            "before": {"due": t["due"]}, "after": {"due": after},
            "overdue_days": t["overdue_days"],
        })
        if len(todo_items) >= MAX_ITEMS:
            break

    phase_items: list[dict] = []
    for ph in data["phases"]:
        if ph["status"] == "done" or not ph["end_date"] or ph["todo"] == 0:
            continue
        end = _parse(ph["end_date"])
        if end is None or end >= today:
            continue
        after = _shift(ph["end_date"], drift, floor)
        if not after or after == ph["end_date"]:
            continue
        phase_items.append({
            "id": ph["phase_id"], "name": ph["name"],
            "before": {"end_date": ph["end_date"]}, "after": {"end_date": after},
        })

    if not todo_items and not phase_items:
        raise ValueError("没有可顺延的逾期任务或超期阶段（可能已全部处理）")

    diff = {
        "todos": todo_items,
        "phases": phase_items,
        "summary": {"shift_days": drift, "todos": len(todo_items),
                    "phases": len(phase_items)},
    }
    reason = _reason_text(data, drift)
    title = f"顺延 {drift} 天：{len(todo_items)} 条任务" + (
        f"、{len(phase_items)} 个阶段" if phase_items else "")

    conn = db.conn()
    cur = conn.execute(
        "INSERT INTO workspace.plan_adjustments"
        " (project_id, kind, title, reason, payload_json, diff_json, status, created_at)"
        " VALUES (?,?,?,?,?,?, 'proposed', datetime('now','localtime'))",
        (int(project_id), kind, title, reason,
         json.dumps({"shift_days": drift, "gap_kinds": [g["kind"] for g in data["gaps"]]},
                    ensure_ascii=False),
         json.dumps(diff, ensure_ascii=False)))
    conn.commit()
    audit_log("plan-adjust-propose", f"project={project_id} adj={cur.lastrowid} shift={drift}")

    return {"adjustment_id": cur.lastrowid, "status": "proposed",
            "title": title, "reason": reason, "diff": diff,
            "requires_confirmation": True,
            "confirm_hint": f"调用 POST /api/space/plans/{project_id}/adjustments/"
                            f"{cur.lastrowid}/apply 才会真正修改数据"}


def apply_proposal(project_id: int, adjustment_id: int,
                   user: dict | None = None) -> dict:
    """应用提案：单事务，逐条校验 before，任一不符整笔回滚。"""
    conn = db.conn()
    row = conn.execute(
        "SELECT * FROM workspace.plan_adjustments WHERE id = ? AND project_id = ?",
        (int(adjustment_id), int(project_id))).fetchone()
    if row is None:
        raise ValueError(f"提案 {adjustment_id} 不存在或不属于项目 {project_id}")
    if row["status"] != "proposed":
        raise ValueError(f"提案当前状态为 {row['status']}，只有 proposed 可以应用")

    diff = json.loads(row["diff_json"] or "{}")
    stale: list[str] = []
    applied_todos = 0
    applied_phases = 0

    conn.execute("BEGIN")
    try:
        for item in diff.get("todos") or []:
            cur = conn.execute(
                "SELECT due, done FROM workspace.todos WHERE id = ? AND project_id = ?",
                (item["id"], int(project_id))).fetchone()
            if cur is None:
                stale.append(f"任务 #{item['id']} 已不存在")
                continue
            if (cur["due"] or "") != item["before"]["due"]:
                stale.append(f"任务 #{item['id']} 截止日已被改为 {cur['due'] or '空'}")
                continue
            if cur["done"]:
                stale.append(f"任务 #{item['id']} 已完成，无需顺延")
                continue
            conn.execute("UPDATE workspace.todos SET due = ? WHERE id = ?",
                         (item["after"]["due"], item["id"]))
            applied_todos += 1

        for item in diff.get("phases") or []:
            cur = conn.execute(
                "SELECT end_date FROM workspace.plan_phases WHERE id = ? AND project_id = ?",
                (item["id"], int(project_id))).fetchone()
            if cur is None:
                stale.append(f"阶段 #{item['id']} 已不存在")
                continue
            if (cur["end_date"] or "") != item["before"]["end_date"]:
                stale.append(f"阶段 #{item['id']} 结束日已被改为 {cur['end_date'] or '空'}")
                continue
            conn.execute("UPDATE workspace.plan_phases SET end_date = ? WHERE id = ?",
                         (item["after"]["end_date"], item["id"]))
            applied_phases += 1

        if stale:
            conn.rollback()
            raise ValueError("提案已过期，数据在此期间发生变化，请重新生成：" +
                             "；".join(stale[:5]))

        conn.execute(
            "UPDATE workspace.plan_adjustments"
            " SET status = 'applied', applied_at = datetime('now','localtime')"
            " WHERE id = ?", (int(adjustment_id),))
        conn.commit()
    except Exception:
        try:
            conn.rollback()
        except Exception:
            pass
        raise

    audit_log("plan-adjust-apply",
              f"project={project_id} adj={adjustment_id} todos={applied_todos} "
              f"phases={applied_phases}",
              user=(user or {}).get("username", "-"))
    return {"ok": True, "adjustment_id": int(adjustment_id), "status": "applied",
            "applied": {"todos": applied_todos, "phases": applied_phases}}


def reject_proposal(project_id: int, adjustment_id: int,
                    user: dict | None = None) -> dict:
    conn = db.conn()
    cur = conn.execute(
        "UPDATE workspace.plan_adjustments SET status = 'rejected'"
        " WHERE id = ? AND project_id = ? AND status = 'proposed'",
        (int(adjustment_id), int(project_id)))
    conn.commit()
    if cur.rowcount == 0:
        raise ValueError("提案不存在或已被处理")
    audit_log("plan-adjust-reject", f"project={project_id} adj={adjustment_id}",
              user=(user or {}).get("username", "-"))
    return {"ok": True, "status": "rejected"}


def list_adjustments(project_id: int, status: str = "", limit: int = 20) -> list[dict]:
    sql = ("SELECT id, project_id, kind, title, reason, diff_json, status,"
           " created_at, applied_at FROM workspace.plan_adjustments WHERE project_id = ?")
    params: list = [int(project_id)]
    if status:
        sql += " AND status = ?"
        params.append(status)
    sql += " ORDER BY id DESC LIMIT ?"
    params.append(max(1, min(50, int(limit))))
    out = []
    for r in db.conn().execute(sql, params):
        item = dict(r)
        try:
            item["diff"] = json.loads(item.pop("diff_json") or "{}")
        except ValueError:
            item["diff"] = {}
        out.append(item)
    return out
