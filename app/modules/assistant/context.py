"""页面上下文 → 事件素材（`allowlist`）。

**前端只传 route 与实体 id，绝不传任何数字**：所有计数、进度、风险都由服务端
按 allowlist 现取。理由很直接 —— 数字一旦来自客户端，模型就会引用一个
没人能复核的假事实，而"主动说错话"比"不说话"更伤信任。

未知 route / 未列出的实体 → 400（`unsupported_route`），且**不写库**：
前端拿到 400 静默忽略即可，不能因为拼错一个路由名就往表里塞脏事件。
"""
import logging
from datetime import date

from app.core.database import db

logger = logging.getLogger(__name__)

# route（vue-router name）→ 事件种类 + 是否允许实体 id
ROUTES = {
    "space-dashboard": {"kind": "daily_brief", "entity": False},
    "space-todos": {"kind": "todo_insight", "entity": False},
    "space-projects": {"kind": "project_insight", "entity": True},
    "space-site-projects": {"kind": "project_insight", "entity": True},
    "space-projects-manage": {"kind": "project_insight", "entity": True},
    "space-notes": {"kind": "note_insight", "entity": True},
    "space-pomodoro": {"kind": "focus_insight", "entity": False},
    "space-ai-chat": {"kind": "chat_injected", "entity": False},
    "space-ai-config": {"kind": "chat_injected", "entity": False},
    "space-ai": {"kind": "chat_injected", "entity": False},
}

MAX_FACT_CHARS = 400


def _today() -> str:
    return date.today().isoformat()


def _todo_counts() -> dict:
    """今日到期 / 逾期计数：直接查库，与 `GET /workspace/todos?done=0` 同一口径。"""
    from app.modules.workspace import service as workspace_service

    total = workspace_service.list_todos(limit=1, done=0)["total"]
    today = _today()
    conn = db.conn()
    due_today = conn.execute(
        "SELECT COUNT(*) AS n FROM workspace.todos WHERE done = 0 AND due = ?",
        (today,)).fetchone()["n"]
    overdue = conn.execute(
        "SELECT COUNT(*) AS n FROM workspace.todos WHERE done = 0 AND due <> '' AND due < ?",
        (today,)).fetchone()["n"]
    return {"open_todos": int(total), "due_today": int(due_today), "overdue": int(overdue)}


def _open_alerts(limit: int = 5) -> list[dict]:
    from app.modules.plans import alerts as plan_alerts

    try:
        return plan_alerts.list_alerts(status="open", limit=limit).get("items") or []
    except Exception:                                  # noqa: BLE001
        logger.warning("assistant.context: 读取计划提醒失败", exc_info=True)
        return []


def greeting_payload() -> dict:
    """问候用的事实素材：只有待办计数。

    问候是"我在这儿"的一句话，不需要也不应该塞进项目/周报细节；
    取数失败时返回空 dict（compose 的规则文案会退化成"0 项"，仍可显示）。
    """
    try:
        return _todo_counts()
    except Exception:                                  # noqa: BLE001
        logger.warning("assistant.context: 问候取数失败", exc_info=True)
        return {}


# ---------- 各页面素材 ----------

def _daily_brief(_entity_id: int) -> dict:
    counts = _todo_counts()
    alerts = _open_alerts(5)
    payload = dict(counts)
    payload["top_alert"] = (alerts[0]["title"] if alerts else "")
    payload["alert_count"] = len(alerts)
    try:
        from app.modules.plans import service as plan_service
        payload["plan_projects"] = len(plan_service.list_plan_projects())
    except Exception:                                  # noqa: BLE001
        payload["plan_projects"] = 0
    return {"payload": payload, "scope": "page:space-dashboard", "window": "day:" + _today()}


def _todo_insight(_entity_id: int) -> dict:
    payload = _todo_counts()
    return {"payload": payload, "scope": "page:space-todos", "window": "day:" + _today()}


def _project_insight(entity_id: int) -> dict:
    """项目页上下文，**区分两种"没有"**：

    - `entity_id` 缺省/为 0：没指定项目 → 给「项目概览」（数量/进行中/风险），
      scope 用 `page:space-projects`，**不是 404**。列表页拿不到上下文就等于
      这个页面永远不该有问候，与实际体验不符。
    - `entity_id` 给了但查不到：返回 {} → 路由层 404 `entity_not_found`
      （那说明前端拿着一个已删除的 id，属于真错误）。
    - 概览也拿不到数据（一个带计划的项目都没有）：返回 `skipped='no_entity'`
      → 路由层 200，前端静默忽略且**不永久标记已上报**（下次进页面还会再试）。
    """
    from app.modules.plans import analysis, service as plan_service

    if entity_id:
        detail = plan_service.plan_detail(entity_id)
        if detail is None:
            return {}
        gaps: list[dict] = []
        try:
            gaps = (analysis.analyze_gaps(entity_id) or {}).get("gaps") or []
        except Exception:                              # noqa: BLE001
            logger.warning("assistant.context: analyze_gaps 失败 project_id=%s", entity_id,
                           exc_info=True)
        progress = detail["progress"]
        payload = {
            "project_id": entity_id,
            "name": detail["project"]["name"],
            "total": progress["total"], "done": progress["done"],
            "overdue": progress["overdue"], "rate": progress["rate"],
            "phase": (detail.get("current_phase") or {}).get("name") or "",
            "gap_count": len(gaps),
            "top_gap": (gaps[0]["title"] if gaps else ""),
        }
        return {"payload": payload, "scope": f"project:{entity_id}",
                "window": "day:" + _today()}

    # —— 列表页：项目概览 ——
    try:
        projects = plan_service.list_plan_projects()
    except Exception:                                  # noqa: BLE001
        logger.warning("assistant.context: 读取计划项目失败", exc_info=True)
        projects = []
    if not projects:
        return {"skipped": "no_entity"}
    alerts = _open_alerts(5)
    active = [p for p in projects if (p.get("status") or "") == "building"]
    top = next((a for a in alerts if a.get("title")), None)
    payload = {
        "project_count": len(projects),
        "active_count": len(active),
        "risk_count": len(alerts),
        "top_risk": (top or {}).get("title") or "",
    }
    return {"payload": payload, "scope": "page:space-projects", "window": "day:" + _today()}


def _note_insight(entity_id: int) -> dict:
    conn = db.conn()
    total = conn.execute("SELECT COUNT(*) AS n FROM workspace.notes").fetchone()["n"]
    payload = {"notes": int(total), "latest_title": "", "note_id": 0}
    if entity_id:
        row = conn.execute("SELECT id, title FROM workspace.notes WHERE id = ?",
                           (entity_id,)).fetchone()
        if row is None:
            return {}
        payload["note_id"] = int(row["id"])
        payload["latest_title"] = row["title"] or ""
        return {"payload": payload, "scope": f"note:{entity_id}",
                "window": "day:" + _today()}
    row = conn.execute(
        "SELECT title FROM workspace.notes ORDER BY updated_at DESC, id DESC LIMIT 1"
    ).fetchone()
    payload["latest_title"] = (row["title"] if row else "") or ""
    return {"payload": payload, "scope": "page:space-notes", "window": "day:" + _today()}


def _focus_insight(_entity_id: int) -> dict:
    from app.modules.space import service as space_service

    data = space_service.focus_summary(7)
    days = int(data.get("days") or 7)
    minutes = sum(int(d.get("minutes") or 0) for d in data.get("by_day") or [])
    sessions = sum(int(d.get("sessions") or 0) for d in data.get("by_day") or [])
    payload = {"days": days, "minutes": int(minutes), "sessions": int(sessions),
               "today_minutes": int((data.get("today") or {}).get("minutes") or 0)}
    return {"payload": payload, "scope": "page:space-pomodoro", "window": "day:" + _today()}


def _chat_injected(_entity_id: int) -> dict:
    from app.modules.ai import config_store

    try:
        view = config_store.public_view()
    except Exception:                                  # noqa: BLE001
        view = {}
    last = view.get("last_test") or {}
    payload = {"model": view.get("model") or "", "has_key": bool(view.get("has_key")),
               "last_ok": bool(last.get("ok")), "configured": bool(view.get("base_url"))}
    return {"payload": payload, "scope": "page:space-ai-chat", "window": "day:" + _today()}


_BUILDERS = {
    "daily_brief": _daily_brief,
    "todo_insight": _todo_insight,
    "project_insight": _project_insight,
    "note_insight": _note_insight,
    "focus_insight": _focus_insight,
    "chat_injected": _chat_injected,
}


def facts_of(payload: dict) -> str:
    """把 payload 压成 ≤400 字的"事实块"（进 prompt 的可读版本）。

    刻意只做键值展平、不排序不加工 —— 与 payload 一一对应，
    排障时能一眼看出"模型看到的就是这些"。
    """
    parts: list[str] = []
    for key, value in (payload or {}).items():
        if value in ("", None):
            continue
        parts.append(f"{key}={value}")
    text = "；".join(parts)
    return text[:MAX_FACT_CHARS]


def build(route: str, entity_id: int = 0) -> dict | None:
    """按 route 生成素材；未知 route 或实体不存在都返回 None。

    路由层先用 `ROUTES` 判定 400（未知 route），再调本函数 —— 此时拿到 None
    就只可能是"实体不存在/取数失败"，转 404。两种情况不能混成同一个码：
    400 是前端拼错了，404 是数据没了，处理方式完全不同。
    """
    spec = ROUTES.get((route or "").strip())
    if spec is None:
        return None
    builder = _BUILDERS.get(spec["kind"])
    if builder is None:
        return None
    try:
        built = builder(int(entity_id or 0) if spec["entity"] else 0)
    except Exception:                                  # noqa: BLE001
        logger.warning("assistant.context: 构建素材失败 route=%s entity=%s",
                       route, entity_id, exc_info=True)
        return None
    if not built:
        return None
    # "没有可说的"（不是错误）：200 + skipped，不写库、前端可下次再试
    if built.get("skipped"):
        return built
    built["kind"] = spec["kind"]
    built["facts"] = facts_of(built["payload"])
    return built
