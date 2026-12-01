"""计划差异分析（P2.5）：把「计划里写的」和「实际做的」对齐，产出可解释的差距清单。

数据只来自两张表，全部现算：
    workspace.todos        done / due / phase_id
    workspace.plan_phases  start_date / end_date / sort_order

不接受任何外部传入的百分比——模型想说明进度只能引用本模块的结果。

gap 类型（adjust 与 alerts 都基于它，避免三处各写一套判定）：

| kind             | 判定                                            | 级别 |
|------------------|-------------------------------------------------|------|
| `task_overdue`   | 未完成且 `due < 今天`                           | high / medium |
| `task_due_soon`  | 未完成且 `0 ≤ due − 今天 ≤ 3`                   | high / medium |
| `task_stale`     | 未完成且创建已满 14 天                          | medium |
| `phase_stalled`  | 阶段 `end_date` 已过，但仍有未完成任务           | high |
| `plan_lagging`   | 时间进度 − 实际完成率 ≥ 20 个百分点             | medium |
| `next_phase_soon`| 下一阶段 3 天内开始，当前阶段仍未完成           | medium |
| `high_priority_backlog` | priority ∈ {1,2} 的未完成任务 ≥ 5 条     | high / medium |
| `load_spike`     | 某一天未完成任务数 ≥ 5                          | high / medium |

P2.6 新增的 4 类（`task_due_soon` / `task_stale` / `high_priority_backlog` /
`load_spike`）全部只看 `todos` 的 `done / due / priority / created_at` 四个字段，
不需要新表也不需要迁移；evidence 里一律带可复核的数字与任务 ID。

设计取舍：`build_suggestions`（P2.4）面向"给人看的一句话建议"，
本模块面向"给程序用的结构化差异"，两者口径一致但用途不同，故不合并，
也不改动既有函数的行为。
"""
from datetime import date

from app.core.database import db
from app.modules.plans import service as plan_service

LAG_POINTS = 20              # 落后阈值（百分点），与 P2.4 建议口径一致
NEXT_PHASE_WINDOW_DAYS = 3   # 下一阶段进入"即将开始"的窗口
DUE_SOON_DAYS = 3            # 「临近到期」的窗口（含今天）
STALE_DAYS = 14              # 创建满 14 天仍未完成 → 陈旧
BACKLOG_PRIORITIES = (1, 2)  # 重要 / 紧急
BACKLOG_COUNT = 5            # 重要/紧急积压 ≥5 条算风险
LOAD_SPIKE_COUNT = 5         # 单日未完成任务数 ≥5 算堆积
GAP_TASK_CAP = 8             # 单个 gap 里最多列出的任务条数
OVERDUE_HIGH_COUNT = 3       # 逾期 ≥3 项算 high

PHASE_BRIEF = ("phase_id", "name", "start_date", "end_date", "status",
               "total", "done", "todo", "overdue", "rate")


def today() -> date:
    return date.today()


def _parse_day(day: str) -> date | None:
    try:
        return date.fromisoformat((day or "").strip())
    except (TypeError, ValueError):
        return None


def list_tasks(project_id: int) -> list[dict]:
    """项目下所有任务（含未归入阶段的），带上阶段名与逾期天数。

    一次 JOIN 取完，避免"每阶段一次查询"的 N+1；排序与 P2.4 一致（未完成优先、按截止日）。
    """
    rows = db.conn().execute(
        "SELECT t.id, t.content, t.done, t.due, t.priority, t.phase_id, t.created_at,"
        "       COALESCE(ph.name, '') AS phase_name"
        " FROM workspace.todos t"
        " LEFT JOIN workspace.plan_phases ph ON ph.id = t.phase_id"
        " WHERE t.project_id = ?"
        " ORDER BY t.done ASC, t.due ASC, t.id ASC", (int(project_id),))
    now = today()
    out: list[dict] = []
    for r in rows:
        due = r["due"] or ""
        late_days = 0
        made = _parse_day(due)
        if due and not r["done"] and (made is None or made < now):
            late_days = (now - made).days if made else 1
        created = _parse_day((r["created_at"] or "")[:10])
        age_days = (now - created).days if created else 0
        out.append({
            "id": r["id"],
            "title": plan_service.strip_phase_prefix(r["content"], r["phase_name"]),
            "content": r["content"],
            "done": bool(r["done"]),
            "due": due,
            "priority": r["priority"],
            "phase_id": r["phase_id"] or 0,
            "phase_name": r["phase_name"],
            "overdue_days": late_days,
            "created_at": r["created_at"] or "",
            "age_days": age_days,
        })
    return out


def expected_rate(plan: dict) -> int | None:
    """按时间轴推算"今天应该完成多少"。日期缺失或非法时返回 None（不猜）。"""
    start = _parse_day(plan.get("start_date") or "")
    end = _parse_day(plan.get("end_date") or "")
    total_days = int(plan.get("total_days") or 0)
    if not start or not end or total_days <= 0:
        return None
    elapsed = (min(today(), end) - start).days + 1
    return max(0, min(100, int(round(elapsed / total_days * 100))))


def _task_brief(t: dict) -> dict:
    return {"id": t["id"], "title": t["title"], "due": t["due"],
            "phase": t["phase_name"], "days_overdue": t["overdue_days"]}


def analyze_gaps(project_id: int) -> dict | None:
    """差异全貌；项目没有分阶段计划时返回 None（与 plan_detail 的契约一致）。"""
    detail = plan_service.plan_detail(project_id)
    if detail is None:
        return None

    now = today()
    iso = now.isoformat()
    prog = detail["progress"]
    plan = detail["plan"]
    tasks = list_tasks(project_id)
    gaps: list[dict] = []

    # ① 逾期任务：按数量分级，evidence 里带最久天数，避免模型夸大
    late = [t for t in tasks if t["overdue_days"] > 0]
    if late:
        worst = max(t["overdue_days"] for t in late)
        gaps.append({
            "kind": "task_overdue",
            "level": "high" if len(late) >= OVERDUE_HIGH_COUNT else "medium",
            "title": f"{len(late)} 项任务已逾期",
            "detail": f"最久逾期 {worst} 天；未完成且截止日已过的任务共 {len(late)} 项。"
                      f"建议把这批任务的截止日期顺延，或明确放弃其中不再做的。",
            "evidence": {"count": len(late), "max_days": worst,
                         "task_ids": [t["id"] for t in late[:GAP_TASK_CAP]]},
            "tasks": [_task_brief(t) for t in late[:GAP_TASK_CAP]],
        })

    # ② 阶段停滞：阶段计划结束日已过但未完成
    stalled = []
    for ph in detail["phases"]:
        if ph["status"] == "done" or not ph["end_date"]:
            continue
        end = _parse_day(ph["end_date"])
        if end and end < now:
            stall_days = (now - end).days
            stalled.append(ph["phase_id"])
            gaps.append({
                "kind": "phase_stalled",
                "level": "high",
                "title": f"阶段「{ph['name']}」已过截止日 {stall_days} 天",
                "detail": f"该阶段计划结束于 {ph['end_date']}，当前还有 {ph['todo']} 项未完成"
                          f"（完成率 {ph['rate']}%）。建议顺延该阶段截止日，或把它未做完的任务"
                          f"并入下一阶段。",
                "evidence": {"phase_id": ph["phase_id"], "phase_name": ph["name"],
                             "end_date": ph["end_date"],
                             "stall_days": stall_days, "todo": ph["todo"],
                             "rate": ph["rate"]},
            })

    # ③ 时间进度落后
    exp = expected_rate(plan)
    lag_points = 0
    if exp is not None:
        lag_points = max(0, exp - prog["rate"])
        if lag_points >= LAG_POINTS:
            gaps.append({
                "kind": "plan_lagging",
                "level": "medium",
                "title": f"时间过了 {exp}%，只完成 {prog['rate']}%",
                "detail": f"计划周期 {plan['total_days']} 天（{plan['start_date']} ~ "
                          f"{plan['end_date']}），按时间应完成 {exp}%，实际 {prog['done']}/"
                          f"{prog['total']}（{prog['rate']}%），落后 {lag_points} 个百分点。",
                "evidence": {"expected_rate": exp, "actual_rate": prog["rate"],
                             "lag_points": lag_points, "total_days": plan["total_days"],
                             "elapsed_due": iso},
            })

    # ④ 下一阶段即将开始，当前阶段没收尾
    nxt, cur = detail["next_phase"], detail["current_phase"]
    if nxt and nxt["start_date"] and cur and cur["status"] != "done":
        start = _parse_day(nxt["start_date"])
        if start and 0 <= (start - now).days <= NEXT_PHASE_WINDOW_DAYS:
            gaps.append({
                "kind": "next_phase_soon",
                "level": "medium",
                "title": f"下一阶段「{nxt['name']}」{(start - now).days} 天后开始",
                "detail": f"下一阶段将于 {nxt['start_date']} 开始，但当前阶段「{cur['name']}」"
                          f"还有 {cur['todo']} 项未完成。建议先收尾当前阶段，或推迟下一阶段起始日。",
                "evidence": {"phase_id": nxt["phase_id"], "next_start": nxt["start_date"],
                             "days_to_start": (start - now).days,
                             "current_phase": cur["name"], "current_todo": cur["todo"]},
            })

    # ⑤ 临近到期：3 天内（含今天）到期且未完成
    open_tasks = [t for t in tasks if not t["done"]]
    due_soon: list[tuple[int, dict]] = []
    for t in open_tasks:
        made = _parse_day(t["due"])
        if made is None:
            continue
        days = (made - now).days
        if 0 <= days <= DUE_SOON_DAYS:
            due_soon.append((days, t))
    due_soon.sort(key=lambda x: (x[0], x[1]["id"]))
    if due_soon:
        soonest = due_soon[0][0]
        gaps.append({
            "kind": "task_due_soon",
            "level": "high" if (soonest <= 1 or len(due_soon) >= 3) else "medium",
            "title": f"{len(due_soon)} 项任务 {DUE_SOON_DAYS} 天内到期",
            "detail": f"最近一项在 {soonest} 天后到期（{due_soon[0][1]['due']}），"
                      f"共 {len(due_soon)} 项未完成任务落在 {DUE_SOON_DAYS} 天窗口内。"
                      f"建议优先处理，或把明显做不完的挪到后面。",
            "evidence": {"count": len(due_soon), "min_days": soonest,
                         "window_days": DUE_SOON_DAYS,
                         "task_ids": [t["id"] for _, t in due_soon[:GAP_TASK_CAP]]},
            "tasks": [_task_brief(t) for _, t in due_soon[:GAP_TASK_CAP]],
        })

    # ⑥ 陈旧任务：创建满 14 天仍未完成（age_days 基于 todos.created_at 现算）
    stale = [t for t in open_tasks if t["age_days"] >= STALE_DAYS]
    if stale:
        oldest = max(t["age_days"] for t in stale)
        gaps.append({
            "kind": "task_stale",
            "level": "high" if len(stale) >= OVERDUE_HIGH_COUNT else "medium",
            "title": f"{len(stale)} 项任务已挂起 {STALE_DAYS} 天以上",
            "detail": f"最久的一项已创建 {oldest} 天仍未完成。长期挂起的任务通常是"
                      f"「其实不打算做了」或「大到无法开始」，建议拆小或明确删除。",
            "evidence": {"count": len(stale), "max_age_days": oldest,
                         "threshold_days": STALE_DAYS,
                         "task_ids": [t["id"] for t in stale[:GAP_TASK_CAP]]},
            "tasks": [_task_brief(t) for t in stale[:GAP_TASK_CAP]],
        })

    # ⑦ 重要/紧急积压：priority=1/2 的未完成 ≥5 条
    backlog = [t for t in open_tasks if int(t["priority"] or 0) in BACKLOG_PRIORITIES]
    if len(backlog) >= BACKLOG_COUNT:
        urgent = sum(1 for t in backlog if int(t["priority"] or 0) == 2)
        gaps.append({
            "kind": "high_priority_backlog",
            "level": "high" if len(backlog) >= BACKLOG_COUNT * 2 else "medium",
            "title": f"{len(backlog)} 项重要/紧急任务积压",
            "detail": f"未完成任务里有 {len(backlog)} 条被标为重要或紧急（其中紧急 {urgent} 条），"
                      f"超过 {BACKLOG_COUNT} 条的阈值。标记过多等于没有标记，"
                      f"建议用重排优先级把真正要紧的挑出来。",
            "evidence": {"count": len(backlog), "urgent": urgent,
                         "threshold": BACKLOG_COUNT,
                         "priorities": list(BACKLOG_PRIORITIES),
                         "task_ids": [t["id"] for t in backlog[:GAP_TASK_CAP]]},
            "tasks": [_task_brief(t) for t in backlog[:GAP_TASK_CAP]],
        })

    # ⑧ 单日堆积：某一天未完成任务数 ≥5（同一天扎堆，实际做不完）
    by_due: dict[str, list[dict]] = {}
    for t in open_tasks:
        if t["due"]:
            by_due.setdefault(t["due"], []).append(t)
    peak_day, peak_load = "", 0
    if by_due:
        peak_day, peak_tasks = max(by_due.items(), key=lambda kv: (len(kv[1]), kv[0]))
        peak_load = len(peak_tasks)
    if peak_load >= LOAD_SPIKE_COUNT:
        gaps.append({
            "kind": "load_spike",
            "level": "high" if peak_load >= LOAD_SPIKE_COUNT * 2 else "medium",
            "title": f"{peak_day} 单日堆积 {peak_load} 项任务",
            "detail": f"{peak_day} 这一天有 {peak_load} 项未完成任务同时到期，"
                      f"超过单日 {LOAD_SPIKE_COUNT} 项的阈值。建议用「重排日期」把这一天的"
                      f"任务摊到剩余天数里，而不是当天集体逾期。",
            "evidence": {"date": peak_day, "count": peak_load,
                         "threshold": LOAD_SPIKE_COUNT,
                         "task_ids": [t["id"] for t in peak_tasks[:GAP_TASK_CAP]]},
            "tasks": [_task_brief(t) for t in peak_tasks[:GAP_TASK_CAP]],
        })

    levels = {"high": 0, "medium": 0, "info": 0}
    for g in gaps:
        levels[g["level"]] = levels.get(g["level"], 0) + 1
    return {
        "project_id": detail["project"]["id"],
        "name": detail["project"]["name"],
        "today": iso,
        "plan": plan,
        "progress": prog,
        "expected_rate": exp,
        "lag_points": lag_points,
        "phases": [{k: ph[k] for k in PHASE_BRIEF} for ph in detail["phases"]],
        "current_phase": detail["current_phase"],
        "next_phase": detail["next_phase"],
        "unassigned": detail["unassigned"],
        "gaps": gaps,
        "summary": {
            "gap_count": len(gaps),
            "levels": levels,
            "overdue_tasks": len(late),
            "stalled_phases": len(stalled),
            "due_soon_tasks": len(due_soon),
            "stale_tasks": len(stale),
            "priority_backlog": len(backlog),
            "load_peak": peak_load,
            "load_peak_day": peak_day,
            "unfinished": prog["total"] - prog["done"],
        },
    }


def drift_days(analysis: dict) -> int:
    """按最大偏差折算"该顺延几天"（0 表示无明显偏差）。

    三个来源取最大：逾期最久天数、阶段超期天数、按落后百分点折算的天数。
    上限 30 天，避免一次把计划推到不可信的远期。
    """
    spans: list[int] = []
    total_days = int((analysis.get("plan") or {}).get("total_days") or 0)
    for g in analysis.get("gaps") or []:
        ev = g.get("evidence") or {}
        if g["kind"] == "task_overdue":
            spans.append(int(ev.get("max_days") or 0))
        elif g["kind"] == "phase_stalled":
            spans.append(int(ev.get("stall_days") or 0))
        elif g["kind"] == "plan_lagging" and total_days:
            spans.append(max(1, int(round(analysis.get("lag_points", 0) / 100 * total_days))))
    spans = [s for s in spans if s > 0]
    if not spans:
        return 0
    return max(1, min(30, max(spans)))
