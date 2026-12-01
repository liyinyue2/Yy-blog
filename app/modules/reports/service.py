"""周报复盘：全部数字现算，模型不参与任何计数。

口径（每个数字的来源表与字段都写在这里，改口径先改这一段）：

| 指标 | 来源 | 条件 |
|---|---|---|
| 本周新增任务 | `workspace.todos.created_at` | `substr(created_at,1,10) BETWEEN week_start AND week_end` |
| 本周完成 | `workspace.todos.completed_at` | `done = 1 AND substr(completed_at,1,10) BETWEEN week_start AND week_end` |
| 本周到期任务 | `workspace.todos.due` | `due BETWEEN week_start AND week_end` |
| 本周按期完成（对比口径） | 同上 + `done` | `due IN week AND done = 1` |
| 本周逾期未完成 | 同上 + `done` + `due` | `due IN week AND done = 0 AND due < as_of` |
| 累计逾期 | `workspace.todos.due/done` | `done = 0 AND due <> '' AND due < today` |
| 专注时长 | `pomodoro_sessions.minutes` | `completed = 1 AND substr(started_at,1,10) BETWEEN week_start AND week_end` |
| 计划表现 | `plans.service.progress_only` | 只读复用，不在此处复制 SQL |

`as_of = min(today, week_end)`：当前周看"截至今天"，历史周看"到那周末"，
这样重算历史周不会因为"今天又过了一周"而数字漂移。

P2.6 起「本周完成」以 `completed_at` 为准；`completed_by_due` 保留旧的
「截止日落在本周且已完成」口径用于对比，`due_done` 作为其兼容别名继续返回。
历史 `done=1` 行的 `completed_at` 在迁移中按 due→created_at 回填，属估算值。
"""
import json
from datetime import date, datetime, timedelta

from app.core.database import db

WEEK_DAYS = 7
FOCUS_TOP_PROJECTS = 5      # 返回给前端/模型的按项目聚合上限
PLAN_LIMIT = 5              # 计划表现最多列 5 个，避免结果膨胀
ADVICE_LIMIT = 4

CAVEATS = [
    "completed_at 为 P2.6 新增字段；历史 done=1 行按 due→created_at 回填，属估算值。",
    "本周完成数以 completed_at 落在本周统计；completed_by_due（due_done 别名）"
    "保留旧的截止日口径，仅用于对比。",
    "past 周重算按 as_of=min(today, week_end) 判定逾期，历史周不会随时间漂移。",
]


# ---------- 周区间 ----------

def parse_day(value: str | None) -> date:
    """把 'YYYY-MM-DD' 解析为日期；空值取今天。非法输入抛 ValueError。"""
    value = (value or "").strip()
    if not value:
        return date.today()
    try:
        return date.fromisoformat(value[:10])
    except ValueError as exc:
        raise ValueError("week 需为 YYYY-MM-DD 格式（可传该周任意一天）") from exc


def week_range(anchor: str | None = None) -> tuple[str, str]:
    """任一天 → 该周 [周一, 周日]。周一为一周第一天（ISO-8601）。"""
    day = parse_day(anchor)
    start = day - timedelta(days=day.weekday())
    return start.isoformat(), (start + timedelta(days=WEEK_DAYS - 1)).isoformat()


# ---------- 取数 ----------

def _tasks(conn, week_start: str, week_end: str, today: str) -> dict:
    as_of = min(today, week_end)
    created = conn.execute(
        "SELECT COUNT(*) AS n,"
        "       COALESCE(SUM(CASE WHEN done = 1 THEN 1 ELSE 0 END), 0) AS done"
        " FROM workspace.todos WHERE substr(created_at, 1, 10) BETWEEN ? AND ?",
        (week_start, week_end)).fetchone()
    completed = conn.execute(
        "SELECT COUNT(*) AS n FROM workspace.todos"
        " WHERE done = 1 AND completed_at <> ''"
        "   AND substr(completed_at, 1, 10) BETWEEN ? AND ?",
        (week_start, week_end)).fetchone()
    due = conn.execute(
        "SELECT COUNT(*) AS n,"
        "       COALESCE(SUM(CASE WHEN done = 1 THEN 1 ELSE 0 END), 0) AS done,"
        "       COALESCE(SUM(CASE WHEN done = 0 AND due < ? THEN 1 ELSE 0 END), 0) AS overdue"
        " FROM workspace.todos WHERE due <> '' AND due BETWEEN ? AND ?",
        (as_of, week_start, week_end)).fetchone()
    totals = conn.execute(
        "SELECT COUNT(*) AS total,"
        "       COALESCE(SUM(CASE WHEN done = 1 THEN 1 ELSE 0 END), 0) AS done,"
        "       COALESCE(SUM(CASE WHEN done = 0 AND due <> '' AND due < ? THEN 1 ELSE 0 END), 0)"
        "         AS overdue"
        " FROM workspace.todos", (today,)).fetchone()

    due_n, due_done = due["n"] or 0, due["done"] or 0
    return {
        "as_of": as_of,
        "created": created["n"] or 0,
        "created_done": created["done"] or 0,
        "completed": completed["n"] or 0,
        "completed_by_due": due_done,
        "due": due_n,
        "due_done": due_done,          # 兼容旧调用/前端；等价于 completed_by_due
        "due_open": max(0, due_n - due_done),
        "due_overdue": due["overdue"] or 0,
        "completion_rate": int(round(due_done / due_n * 100)) if due_n else 0,
        "total": totals["total"] or 0,
        "done_total": totals["done"] or 0,
        "overdue_open": totals["overdue"] or 0,
    }


def _focus(conn, week_start: str, week_end: str) -> dict:
    by_day = [dict(r) for r in conn.execute(
        "SELECT substr(started_at, 1, 10) AS day, COUNT(*) AS sessions,"
        "       COALESCE(SUM(minutes), 0) AS minutes"
        " FROM pomodoro_sessions"
        " WHERE completed = 1 AND substr(started_at, 1, 10) BETWEEN ? AND ?"
        " GROUP BY day ORDER BY day ASC", (week_start, week_end))]
    by_project = [dict(r) for r in conn.execute(
        "SELECT s.project_id AS project_id, COALESCE(p.name, '') AS project,"
        "       COUNT(*) AS sessions, COALESCE(SUM(s.minutes), 0) AS minutes"
        " FROM pomodoro_sessions s LEFT JOIN projects p ON p.id = s.project_id"
        " WHERE s.completed = 1 AND substr(s.started_at, 1, 10) BETWEEN ? AND ?"
        " GROUP BY s.project_id ORDER BY minutes DESC LIMIT ?",
        (week_start, week_end, FOCUS_TOP_PROJECTS))]
    sessions = sum(int(d["sessions"] or 0) for d in by_day)
    minutes = sum(int(d["minutes"] or 0) for d in by_day)
    return {
        "sessions": sessions,
        "minutes": minutes,
        "avg_minutes": (int(round(minutes / sessions)) if sessions else 0),
        "active_days": len(by_day),
        "by_day": [{"day": d["day"], "sessions": int(d["sessions"] or 0),
                    "minutes": int(d["minutes"] or 0)} for d in by_day],
        "by_project": [{"project_id": p["project_id"], "project": p["project"] or "(未归属)",
                        "sessions": int(p["sessions"] or 0),
                        "minutes": int(p["minutes"] or 0)} for p in by_project],
    }


def _plans() -> list[dict]:
    """计划表现：只读复用 plans.service.progress_only（不复制进度算法）。"""
    from app.modules.plans import service as plan_service

    out: list[dict] = []
    for item in plan_service.list_plan_projects():
        detail = plan_service.progress_only(item["id"])
        if not detail:
            continue
        prog = detail["progress"]
        cur = detail.get("current_phase") or {}
        out.append({
            "project_id": detail["project_id"],
            "name": detail["name"],
            "state": detail["plan"].get("state", ""),
            "total": prog.get("total", 0),
            "done": prog.get("done", 0),
            "todo": prog.get("todo", 0),
            "overdue": prog.get("overdue", 0),
            "rate": prog.get("rate", 0),
            "current_phase": cur.get("name", ""),
            "current_phase_rate": cur.get("rate", 0),
            "suggestions": len(detail.get("suggestions") or []),
        })
    # 未完成的排前面，其次按逾期多、完成率低排序；只留前 PLAN_LIMIT 个
    out.sort(key=lambda p: (p["state"] == "done", -p["overdue"], p["rate"]))
    return out[:PLAN_LIMIT]


# ---------- 建议（规则驱动，数字全部来自上面的统计） ----------

def build_advice(tasks: dict, focus: dict, plans: list[dict]) -> list[dict]:
    out: list[dict] = []
    if tasks["due"] and tasks["completion_rate"] < 60:
        out.append({
            "level": "high",
            "text": f"本周到期 {tasks['due']} 项只完成 {tasks['due_done']} 项"
                    f"（{tasks['completion_rate']}%），低于 60%；建议下周把到期任务数减到"
                    f"{max(3, tasks['due_done'] + 2)} 项以内，先保证完成率。",
            "evidence": {"due": tasks["due"], "due_done": tasks["due_done"]},
        })
    if tasks["due_overdue"]:
        out.append({
            "level": "high" if tasks["due_overdue"] >= 3 else "warn",
            "text": f"本周有 {tasks['due_overdue']} 项到期未完成，另有累计逾期 "
                    f"{tasks['overdue_open']} 项；建议逐条改期或直接关闭，不要让逾期常驻。",
            "evidence": {"due_overdue": tasks["due_overdue"],
                         "overdue_open": tasks["overdue_open"]},
        })
    if focus["minutes"] == 0:
        out.append({
            "level": "warn",
            "text": "本周没有已完成的番茄钟记录，专注时长无法统计；"
                    "建议至少记录 1 次，否则「投入」维度永远是空的。",
            "evidence": {"sessions": 0, "minutes": 0},
        })
    elif focus["sessions"] and tasks["due_done"] == 0 and tasks["due"]:
        out.append({
            "level": "warn",
            "text": f"本周专注 {focus['minutes']} 分钟（{focus['sessions']} 次），"
                    f"但到期任务 0 项完成；投入与产出脱节，建议下一次专注直接绑定具体待办。",
            "evidence": {"minutes": focus["minutes"], "due_done": 0},
        })
    for p in plans:
        if p["state"] == "done":
            continue
        if p["overdue"] >= 3:
            out.append({
                "level": "warn",
                "text": f"计划「{p['name']}」有 {p['overdue']}/{p['total']} 项逾期，"
                        f"完成率 {p['rate']}%；建议先把当前阶段「{p['current_phase'] or '-'}」"
                        f"的逾期项收敛再推进。",
                "evidence": {"project_id": p["project_id"], "overdue": p["overdue"]},
            })
    if not out:
        if tasks["due"] or focus["sessions"]:
            out.append({
                "level": "info",
                "text": f"本周到期 {tasks['due']} 项完成 {tasks['due_done']} 项，"
                        f"专注 {focus['minutes']} 分钟，节奏正常，保持即可。",
                "evidence": {"due": tasks["due"], "due_done": tasks["due_done"],
                             "minutes": focus["minutes"]},
            })
        else:
            out.append({
                "level": "info",
                "text": "本周没有到期任务，也没有专注记录；如果这不是休息周，"
                        "建议至少给 1 个项目排 3 条可完成的任务。",
                "evidence": {},
            })
    return out[:ADVICE_LIMIT]


def build_summary(week_start: str, week_end: str, tasks: dict, focus: dict,
                  advice: list[dict]) -> str:
    head = (f"{week_start}~{week_end}：到期 {tasks['due']} 项 / 完成 {tasks['completed']} 项"
            f"（按期 {tasks['completed_by_due']} 项，{tasks['completion_rate']}%），"
            f"逾期 {tasks['due_overdue']} 项，新增 {tasks['created']} 项；"
            f"专注 {focus['minutes']} 分钟 / {focus['sessions']} 次。")
    return head + (" 首要建议：" + advice[0]["text"] if advice else "")


# ---------- 对外 ----------

def compute(week_start: str, week_end: str, today: str | None = None) -> dict:
    """现算一周指标。纯函数语义：不写库。"""
    today = (today or date.today().isoformat())[:10]
    conn = db.conn()
    tasks = _tasks(conn, week_start, week_end, today)
    focus = _focus(conn, week_start, week_end)
    plans = _plans()
    advice = build_advice(tasks, focus, plans)
    return {
        "range": {"week_start": week_start, "week_end": week_end, "days": WEEK_DAYS},
        "tasks": tasks,
        "focus": focus,
        "plans": plans,
        "advice": advice,
        "caveats": list(CAVEATS),
    }


def generate(week: str | None = None, today: str | None = None) -> dict:
    """生成/重算周报快照。同一 week_start+week_end 走 UPSERT，不堆积多份。"""
    week_start, week_end = week_range(week)
    payload = compute(week_start, week_end, today)
    summary = build_summary(week_start, week_end, payload["tasks"], payload["focus"],
                            payload["advice"])
    generated_at = datetime.now().isoformat(timespec="seconds")
    conn = db.conn()
    conn.execute(
        "INSERT INTO weekly_reports (week_start, week_end, payload_json, summary, generated_at)"
        " VALUES (?,?,?,?,?)"
        " ON CONFLICT(week_start, week_end) DO UPDATE SET"
        "   payload_json = excluded.payload_json,"
        "   summary = excluded.summary,"
        "   generated_at = excluded.generated_at",
        (week_start, week_end, json.dumps(payload, ensure_ascii=False), summary, generated_at))
    conn.commit()
    return {"generated": True, "week_start": week_start, "week_end": week_end,
            "generated_at": generated_at, "summary": summary, "payload": payload}


def latest() -> dict | None:
    row = db.conn().execute(
        "SELECT id, week_start, week_end, payload_json, summary, generated_at"
        " FROM weekly_reports ORDER BY week_start DESC, id DESC LIMIT 1").fetchone()
    return _row_out(row) if row else None


def _row_out(row) -> dict:
    try:
        payload = json.loads(row["payload_json"] or "{}")
    except ValueError:
        payload = {}
    return {"id": row["id"], "week_start": row["week_start"], "week_end": row["week_end"],
            "generated_at": row["generated_at"], "summary": row["summary"],
            "payload": payload}


def weekly(week: str | None = None, today: str | None = None) -> dict:
    """指定周：有快照就返回快照（generated=True），没有就现算但不写库。"""
    week_start, week_end = week_range(week)
    row = db.conn().execute(
        "SELECT id, week_start, week_end, payload_json, summary, generated_at"
        " FROM weekly_reports WHERE week_start = ? AND week_end = ?",
        (week_start, week_end)).fetchone()
    if row is not None:
        out = _row_out(row)
        out["generated"] = True
        return out
    payload = compute(week_start, week_end, today)
    return {"id": 0, "week_start": week_start, "week_end": week_end,
            "generated_at": "", "generated": False,
            "summary": build_summary(week_start, week_end, payload["tasks"],
                                     payload["focus"], payload["advice"]),
            "payload": payload}


def history(limit: int = 12) -> list[dict]:
    limit = max(1, min(int(limit), 52))
    rows = db.conn().execute(
        "SELECT id, week_start, week_end, payload_json, summary, generated_at"
        " FROM weekly_reports ORDER BY week_start DESC LIMIT ?", (limit,)).fetchall()
    return [_row_out(r) for r in rows]
