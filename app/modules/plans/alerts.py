"""风险预警（P2.5）：把差异分析结果落成可去重的提醒。

去重是这一层的核心职责，不是"顺手加个唯一索引"：
- `dedup_key = f"{project_id}:{kind}:{窗口}"`，窗口按类型取（见 `_window`），
  **不能用时间戳**，否则每扫一次都是新键，提醒会刷屏；
- 唯一索引是部分索引（`WHERE dedup_key <> ''`），空键的行不参与去重，
  留给人工/调试写入；
- 已 dismiss 的行仍然占着这个键，所以同一窗口内不会复活——
  想让它重新提醒，得等窗口前进（跨天 / 跨周 / 换阶段）。

扫描本身是幂等的：同一天重复调用 `scan()` 只会返回 skipped，不新增行。
"""
import json
import logging
from datetime import date

from app.core.audit import audit_log
from app.core.database import db
from app.modules.plans import analysis
from app.modules.plans import service as plan_service

logger = logging.getLogger(__name__)

LEVEL_ORDER = {"high": 0, "medium": 1, "info": 2}

# 风险种类 → 播报种类。**只做映射，不新增扫描**：
# 任务临期/逾期这两类本来就由下面的 8 类风险算出来，
# 再自己起一个定时器去算一遍会得出两套口径。
RISK_KIND = {
    "task_due_soon": "task_due_soon",
    "task_overdue": "task_overdue",
}


def _window(kind: str, gap: dict, today: date) -> str:
    """同一条风险在多长时间内只提醒一次。

    约定：与"某一天"强相关的按天，与"某个阶段/某一天的具体堆积"绑定的跟实体走，
    属于计划整体状态的按 ISO 周——否则同一状况每扫一次就提醒一次。
    """
    ev = gap.get("evidence") or {}
    if kind in ("phase_stalled", "next_phase_soon"):
        return f"phase{ev.get('phase_id') or 0}"
    if kind == "load_spike":
        # 堆积是按某一天定义的，换一天就是新的风险，必须进窗口
        return f"day{ev.get('date') or today.isoformat()}"
    if kind in ("plan_lagging", "task_stale", "high_priority_backlog"):
        iso = today.isocalendar()
        return f"{iso[0]}W{iso[1]:02d}"          # 计划整体状态：每周最多提醒一次
    return today.isoformat()                      # 逾期 / 临近到期：按天提醒


def _dedup_key(project_id: int, kind: str, window: str) -> str:
    return f"{project_id}:{kind}:{window}"


def scan(project_id: int | None = None) -> dict:
    """扫描计划并写入新提醒；已存在的同键提醒跳过。"""
    plans = plan_service.list_plan_projects()
    if project_id:
        plans = [p for p in plans if int(p["id"]) == int(project_id)]
        if not plans:
            raise ValueError(f"项目 {project_id} 没有分阶段计划")

    conn = db.conn()
    today = date.today()
    created, skipped, scanned = 0, 0, 0
    fresh: list[dict] = []

    for p in plans:
        data = analysis.analyze_gaps(int(p["id"]))
        if data is None:
            continue
        scanned += 1
        for g in data.get("gaps") or []:
            key = _dedup_key(int(p["id"]), g["kind"], _window(g["kind"], g, today))
            cur = conn.execute(
                "INSERT OR IGNORE INTO workspace.plan_alerts"
                " (project_id, level, kind, title, message, evidence_json,"
                "  dedup_key, status, created_at)"
                " VALUES (?,?,?,?,?,?,?, 'open', datetime('now','localtime'))",
                (int(p["id"]), g["level"], g["kind"], g["title"], g["detail"],
                 json.dumps(g.get("evidence") or {}, ensure_ascii=False), key))
            if cur.rowcount:
                created += 1
                fresh.append({"project_id": int(p["id"]), "kind": g["kind"],
                              "level": g["level"], "title": g["title"]})
                _announce(int(p["id"]), p["name"], g, int(cur.lastrowid or 0),
                          len(data.get("gaps") or []))
            else:
                skipped += 1
    conn.commit()
    if created:
        audit_log("plan-alert-scan", f"scanned={scanned} created={created}")
    return {"scanned": scanned, "created": created, "skipped": skipped,
            "new_alerts": fresh[:10]}


def _announce(project_id: int, project_name: str, gap: dict, alert_id: int,
              gap_count: int) -> None:
    """新提醒 → 一条播报事件（**复用已有 30 分钟体检，不新增扫描任务**）。

    - `level='high'` → `project_risk`，`source_ref` 指向 alert id；
    - 任务临期/逾期 → `task_due_soon` / `task_overdue`。
    同一 alert 只会播一次：窗口就是 alert id（行不会被复用）。

    播报失败只记 warning：体检的结果已经落库，不能因为"说不出来"而回滚风险。
    """
    try:
        from app.modules.assistant import events as assistant_events

        uid = assistant_events.default_user_id()
        if uid <= 0:
            return
        evidence = gap.get("evidence") or {}
        tasks = gap.get("tasks") or []
        kind = "project_risk" if gap.get("level") == "high" \
            else RISK_KIND.get(gap.get("kind") or "")
        if not kind:
            return
        if kind == "project_risk":
            payload = {"project_id": int(project_id), "project": project_name,
                       "gap_count": int(gap_count or 0), "title": gap.get("title") or "",
                       "level": gap.get("level") or ""}
        else:
            payload = {"project_id": int(project_id), "project": project_name,
                       "count": int(evidence.get("count") or 0),
                       "max_days": int(evidence.get("max_days") or 0),
                       "min_days": int(evidence.get("min_days") or 0),
                       "content": (tasks[0].get("content") if tasks else "") or ""}
        assistant_events.emit(
            uid, kind, scope=f"alert:{alert_id}", window=str(alert_id),
            payload=payload, source_type="plan_alert", source_ref=str(alert_id))
    except Exception:                                  # noqa: BLE001
        logger.warning("assistant: 风险播报失败 project_id=%s alert=%s",
                       project_id, alert_id, exc_info=True)


def list_alerts(project_id: int = 0, status: str = "open", limit: int = 50) -> dict:
    sql = ("SELECT id, project_id, level, kind, title, message, evidence_json,"
           " status, created_at, read_at FROM workspace.plan_alerts WHERE 1=1")
    params: list = []
    if project_id:
        sql += " AND project_id = ?"
        params.append(int(project_id))
    if status:
        sql += " AND status = ?"
        params.append(status)
    sql += " ORDER BY id DESC LIMIT ?"
    params.append(max(1, min(100, int(limit))))

    items = []
    for r in db.conn().execute(sql, params):
        item = dict(r)
        try:
            item["evidence"] = json.loads(item.pop("evidence_json") or "{}")
        except ValueError:
            item["evidence"] = {}
        items.append(item)
    items.sort(key=lambda x: (LEVEL_ORDER.get(x["level"], 9), -x["id"]))

    counts = {"high": 0, "medium": 0, "info": 0}
    for r in db.conn().execute(
            "SELECT level, COUNT(*) n FROM workspace.plan_alerts"
            " WHERE status = 'open' GROUP BY level"):
        counts[r["level"]] = r["n"]
    return {"total": len(items), "items": items, "open_counts": counts}


def dismiss(alert_id: int) -> dict:
    conn = db.conn()
    cur = conn.execute(
        "UPDATE workspace.plan_alerts"
        " SET status = 'dismissed', read_at = datetime('now','localtime')"
        " WHERE id = ? AND status IN ('open', 'read')", (int(alert_id),))
    conn.commit()
    if cur.rowcount == 0:
        raise ValueError("提醒不存在或已处理")
    return {"ok": True, "id": int(alert_id), "status": "dismissed"}
