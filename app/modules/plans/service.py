"""计划阶段服务：阶段持久化、进度计算、调整建议（单一事实源）。

归属约定：
- 阶段存 workspace.plan_phases，与 workspace.todos 同库，1:N 真实关联；
- project_id 是逻辑外键（projects 在 main 库），写入前由应用层校验存在；
- 阶段 status 由真实任务完成情况推导，**不由模型或人工填写百分比**。

进度口径（全部来自数据库 done/due 字段）：
    total    阶段内任务总数
    done     已完成数
    todo     未完成数
    overdue  未完成且 due < 今天
    rate     round(done / total * 100)，total=0 时为 0
"""
import re
from datetime import date, datetime, timedelta

from app.core.audit import audit_log
from app.core.database import db

PHASE_STATUS = ("pending", "active", "done")
DAYS_RE = re.compile(r"(\d+)\s*[-–~至]\s*(\d+)")
DEFAULT_TOTAL_DAYS = 0


# ---------- 基础查询 ----------

def _today() -> date:
    return date.today()


def list_phases(project_id: int) -> list[dict]:
    rows = db.conn().execute(
        "SELECT id, project_id, name, objective, deliverable, start_date, end_date,"
        "       sort_order, status, created_at"
        " FROM workspace.plan_phases WHERE project_id = ?"
        " ORDER BY sort_order ASC, id ASC", (int(project_id),))
    return [dict(r) for r in rows]


def has_plan(project_id: int) -> bool:
    row = db.conn().execute(
        "SELECT 1 FROM workspace.plan_phases WHERE project_id = ? LIMIT 1",
        (int(project_id),)).fetchone()
    return row is not None


def list_plan_projects() -> list[dict]:
    """所有带阶段的计划项目（含任务计数），供前端/工具挑选。"""
    rows = db.conn().execute(
        "SELECT p.id, p.name, p.summary, p.status,"
        "       COUNT(DISTINCT ph.id) AS phase_count"
        " FROM workspace.plan_phases ph"
        " JOIN projects p ON p.id = ph.project_id"
        " GROUP BY p.id ORDER BY p.id DESC")
    return [dict(r) for r in rows]


def tasks_of_phase(phase_id: int, include_done: bool = True) -> list[dict]:
    sql = ("SELECT id, content, done, due, priority, project_id, phase_id, created_at"
           " FROM workspace.todos WHERE phase_id = ?")
    if not include_done:
        sql += " AND done = 0"
    sql += " ORDER BY done ASC, due ASC, id ASC"
    return [dict(r) for r in db.conn().execute(sql, (int(phase_id),))]


# ---------- 写入 ----------

def parse_day_range(days: str, anchor: date) -> tuple[str, str]:
    """把「第 1-7 天」换算成具体日期；解析不出来就返回空串，绝不猜。"""
    m = DAYS_RE.search(days or "")
    if not m:
        return "", ""
    start = anchor + timedelta(days=int(m.group(1)) - 1)
    end = anchor + timedelta(days=int(m.group(2)) - 1)
    if end < start:
        start, end = end, start
    return start.isoformat(), end.isoformat()


def create_phases(project_id: int, phases: list[dict], anchor: date | None = None,
                  commit: bool = True) -> list[int]:
    """按顺序写入阶段，返回 phase_id 列表（与入参顺序一致）。

    同一 project_id 已有阶段时先清空再写（重跑同一次计划不会累积脏阶段）。
    调用方需保证 phases 已通过 Pydantic 校验。
    """
    conn = db.conn()
    pid = int(project_id)
    anchor = anchor or _today()
    conn.execute("DELETE FROM workspace.plan_phases WHERE project_id = ?", (pid,))
    conn.execute("UPDATE workspace.todos SET phase_id = 0 WHERE project_id = ?", (pid,))
    made: list[int] = []
    now = datetime.now().isoformat(timespec="seconds")
    for i, ph in enumerate(phases):
        start, end = ph.get("start_date") or "", ph.get("end_date") or ""
        if not (start and end):
            start, end = parse_day_range(ph.get("days") or "", anchor)
        cur = conn.execute(
            """INSERT INTO workspace.plan_phases
               (project_id, name, objective, deliverable, start_date, end_date,
                sort_order, status, created_at)
               VALUES (?,?,?,?,?,?,?,?,?)""",
            (pid, ph.get("name") or "", ph.get("objective") or "",
             ph.get("deliverable") or "", start, end, i, "pending", now))
        made.append(cur.lastrowid)
    if commit:
        conn.commit()
    return made


def link_todo(todo_id: int, phase_id: int) -> None:
    db.conn().execute("UPDATE workspace.todos SET phase_id = ? WHERE id = ?",
                      (int(phase_id), int(todo_id)))


# ---------- 进度计算 ----------

def _task_stats(project_id: int) -> tuple[dict[int, dict], dict]:
    """一次聚合出每个阶段与"未分组"的统计，避免 N+1。"""
    today = _today().isoformat()
    rows = db.conn().execute(
        """SELECT phase_id,
                  COUNT(*) AS total,
                  SUM(CASE WHEN done = 1 THEN 1 ELSE 0 END) AS done,
                  SUM(CASE WHEN done = 0 AND due <> '' AND due < ? THEN 1 ELSE 0 END) AS overdue
           FROM workspace.todos WHERE project_id = ? GROUP BY phase_id""",
        (today, int(project_id)))
    by_phase: dict[int, dict] = {}
    unassigned = {"total": 0, "done": 0, "overdue": 0, "todo": 0}
    for r in rows:
        item = {"total": r["total"] or 0, "done": r["done"] or 0,
                "overdue": r["overdue"] or 0, "todo": (r["total"] or 0) - (r["done"] or 0)}
        pid = r["phase_id"] or 0
        if pid == 0:
            unassigned = item
        else:
            by_phase[pid] = item
    return by_phase, unassigned


def _rate(done: int, total: int) -> int:
    return int(round(done / total * 100)) if total else 0


def _phase_status(stats: dict, current_id: int | None, phase: dict) -> str:
    if stats["total"] and stats["done"] == stats["total"]:
        return "done"
    if current_id is not None and phase["id"] == current_id:
        return "active"
    return "pending"


def plan_detail(project_id: int) -> dict | None:
    """计划全貌：项目信息 + 阶段（含任务）+ 进度 + 当前/下一阶段。"""
    conn = db.conn()
    proj = conn.execute(
        "SELECT id, name, summary, description, status, progress, visibility, created_at"
        " FROM projects WHERE id = ?", (int(project_id),)).fetchone()
    if proj is None:
        return None
    phases = list_phases(project_id)
    if not phases:
        return None

    stats_map, unassigned = _task_stats(project_id)
    today = _today().isoformat()

    # 当前阶段 = 第一个未完成且有任务的阶段；全完成则为 None
    current_id = None
    for ph in phases:
        st = stats_map.get(ph["id"], {"total": 0, "done": 0, "overdue": 0, "todo": 0})
        if st["total"] == 0 or st["done"] < st["total"]:
            current_id = ph["id"]
            break

    out_phases = []
    for ph in phases:
        st = stats_map.get(ph["id"], {"total": 0, "done": 0, "overdue": 0, "todo": 0})
        out_phases.append({
            "phase_id": ph["id"],
            "project_id": ph["project_id"],
            "name": ph["name"],
            "objective": ph["objective"],
            "deliverable": ph["deliverable"],
            "start_date": ph["start_date"],
            "end_date": ph["end_date"],
            "sort_order": ph["sort_order"],
            "status": _phase_status(st, current_id, ph),
            "created_at": ph["created_at"],
            "total": st["total"], "done": st["done"], "todo": st["todo"],
            "overdue": st["overdue"], "rate": _rate(st["done"], st["total"]),
            "tasks": [_task_out(t, today, ph["name"]) for t in tasks_of_phase(ph["id"])],
        })

    total = sum(p["total"] for p in out_phases) + unassigned["total"]
    done = sum(p["done"] for p in out_phases) + unassigned["done"]
    overdue = sum(p["overdue"] for p in out_phases) + unassigned["overdue"]

    starts = [p["start_date"] for p in out_phases if p["start_date"]]
    ends = [p["end_date"] for p in out_phases if p["end_date"]]
    start_date = min(starts) if starts else ""
    end_date = max(ends) if ends else ""
    total_days = 0
    if start_date and end_date:
        try:
            total_days = (date.fromisoformat(end_date) - date.fromisoformat(start_date)).days + 1
        except ValueError:
            total_days = 0

    cur = next((p for p in out_phases if p["phase_id"] == current_id), None)
    nxt = None
    if cur is not None:
        idx = out_phases.index(cur)
        nxt = out_phases[idx + 1] if idx + 1 < len(out_phases) else None

    if total and done == total:
        plan_state = "done"
    elif done == 0:
        plan_state = "not_started"
    else:
        plan_state = "in_progress"

    return {
        "project": {"id": proj["id"], "name": proj["name"],
                    "summary": proj["summary"] or "", "status": proj["status"],
                    "visibility": proj["visibility"], "created_at": proj["created_at"]},
        "plan": {"start_date": start_date, "end_date": end_date,
                 "total_days": total_days, "phase_count": len(out_phases),
                 "state": plan_state},
        "progress": {"total": total, "done": done, "todo": total - done,
                     "overdue": overdue, "rate": _rate(done, total)},
        "phases": out_phases,
        "current_phase": _phase_brief(cur),
        "next_phase": _phase_brief(nxt),
        "unassigned": unassigned,
    }


def _task_out(t: dict, today: str, phase_name: str = "") -> dict:
    due = t.get("due") or ""
    return {
        "id": t["id"],
        "content": t["content"],
        "title": strip_phase_prefix(t["content"], phase_name),
        "done": bool(t["done"]),
        "due": due,
        "priority": t["priority"],
        "overdue": bool(due and not t["done"] and due < today),
    }


def strip_phase_prefix(content: str, phase_name: str = "") -> str:
    """把「适应期｜第 1 次训练」还原成「第 1 次训练」。

    前缀只是历史兼容手段（老数据靠它可追溯阶段），有 phase_id 后
    展示层不应再暴露前缀。只剥离「X｜」形式，不动正文里的竖线。
    """
    text = content or ""
    if "｜" not in text:
        return text
    head, _, tail = text.partition("｜")
    if phase_name and head.strip() != phase_name.strip():
        return text
    return tail.strip() or text


def _phase_brief(ph: dict | None) -> dict | None:
    if ph is None:
        return None
    return {"phase_id": ph["phase_id"], "name": ph["name"],
            "start_date": ph["start_date"], "end_date": ph["end_date"],
            "total": ph["total"], "done": ph["done"], "todo": ph["todo"],
            "overdue": ph["overdue"], "rate": ph["rate"], "status": ph["status"]}


def progress_only(project_id: int) -> dict | None:
    detail = plan_detail(project_id)
    if detail is None:
        return None
    return {
        "project_id": detail["project"]["id"],
        "name": detail["project"]["name"],
        "plan": detail["plan"],
        "progress": detail["progress"],
        "phases": [{k: p[k] for k in ("phase_id", "name", "start_date", "end_date",
                                      "status", "total", "done", "todo", "overdue", "rate")}
                   for p in detail["phases"]],
        "current_phase": detail["current_phase"],
        "next_phase": detail["next_phase"],
        "unassigned": detail["unassigned"],
        "suggestions": build_suggestions(detail),
    }


# ---------- 调整建议（规则驱动，只建议不执行） ----------

def build_suggestions(detail: dict) -> list[dict]:
    """按真实进度给出可解释的建议；不改任何数据。

    每条建议都带 evidence（数字来源），避免模型凭感觉扩写。
    """
    out: list[dict] = []
    today = _today().isoformat()
    prog = detail["progress"]
    phases = detail["phases"]

    for ph in phases:
        if ph["status"] == "done" or ph["total"] == 0:
            continue
        if ph["overdue"] >= 3 or (ph["total"] and ph["overdue"] / ph["total"] >= 0.4):
            out.append({
                "kind": "phase_overdue", "level": "high", "phase_id": ph["phase_id"],
                "text": f"阶段「{ph['name']}」有 {ph['overdue']}/{ph['total']} 项逾期，"
                        f"该阶段完成率仅 {ph['rate']}%。建议顺延该阶段截止日期或拆分任务。",
                "evidence": {"overdue": ph["overdue"], "total": ph["total"],
                             "rate": ph["rate"]},
            })
        if ph["end_date"] and ph["end_date"] < today and ph["status"] != "done":
            out.append({
                "kind": "phase_expired", "level": "high", "phase_id": ph["phase_id"],
                "text": f"阶段「{ph['name']}」计划结束于 {ph['end_date']}，当前仍有 "
                        f"{ph['todo']} 项未完成。建议调整该阶段剩余任务的截止日期。",
                "evidence": {"end_date": ph["end_date"], "todo": ph["todo"]},
            })

    # 时间进度 vs 实际进度
    plan = detail["plan"]
    if plan["start_date"] and plan["end_date"] and plan["total_days"]:
        try:
            start = date.fromisoformat(plan["start_date"])
            end = date.fromisoformat(plan["end_date"])
            elapsed = (min(_today(), end) - start).days + 1
            expected = max(0, min(100, int(round(elapsed / plan["total_days"] * 100))))
        except ValueError:
            expected = 0
        if expected - prog["rate"] >= 20:
            out.append({
                "kind": "plan_lagging", "level": "medium",
                "text": f"计划已过 {expected}% 的时间，但只完成 {prog['rate']}%，"
                        f"落后约 {expected - prog['rate']} 个百分点。建议减少低优先级任务或整体顺延。",
                "evidence": {"expected_rate": expected, "actual_rate": prog["rate"],
                             "total": prog["total"], "done": prog["done"]},
            })

    nxt = detail["next_phase"]
    if nxt and nxt["start_date"] and nxt["start_date"] <= (_today() + timedelta(days=3)).isoformat():
        cur = detail["current_phase"]
        if cur and cur["status"] != "done":
            out.append({
                "kind": "next_phase_soon", "level": "medium", "phase_id": nxt["phase_id"],
                "text": f"下一阶段「{nxt['name']}」将于 {nxt['start_date']} 开始，"
                        f"但当前阶段「{cur['name']}」还有 {cur['todo']} 项未完成。"
                        f"建议先收尾当前阶段，或推迟下一阶段起始日。",
                "evidence": {"next_start": nxt["start_date"], "current_todo": cur["todo"]},
            })

    if prog["total"] and prog["done"] == prog["total"]:
        out.append({"kind": "plan_done", "level": "info",
                    "text": f"计划已全部完成（{prog['done']}/{prog['total']}）。"
                            f"建议复盘并把项目状态标记为 maintained。",
                    "evidence": {"done": prog["done"], "total": prog["total"]}})
    return out


def _due_ok(due: str) -> bool:
    try:
        date.fromisoformat(due)
        return True
    except (ValueError, TypeError):
        return False


def toggle_task(project_id: int, todo_id: int, done: bool,
                user: str = "-", ip: str = "-") -> bool:
    '''计划详情页勾选/取消勾选：只改 done 与 completed_at。

    与 workspace.update_todo（全字段更新）不同，这里不重写 content/due/priority，
    避免抽屉用带阶段前缀的标题回写任务正文。任务必须属于本项目。
    '''
    conn = db.conn()
    row = conn.execute(
        "SELECT id FROM workspace.todos WHERE id = ? AND project_id = ?",
        (todo_id, project_id)).fetchone()
    if row is None:
        return False
    if done:
        conn.execute(
            "UPDATE workspace.todos SET done = 1,"
            " completed_at = COALESCE(NULLIF(completed_at, ''), ?) WHERE id = ?",
            (datetime.now().isoformat(timespec="seconds"), todo_id))
    else:
        conn.execute(
            "UPDATE workspace.todos SET done = 0, completed_at = '' WHERE id = ?",
            (todo_id,))
    conn.commit()
    audit_log("plan-task-toggle", "todo#%s done=%d" % (todo_id, int(done)), ip=ip, user=user)
    return True


def reschedule_phase(project_id: int, phase_id: int, mode: str, due: str = "",
                     days: int = 0, user: str = "-", ip: str = "-") -> dict:
    '''阶段批量调期：把阶段内未完成任务的截止日一次性改掉。

    mode='set'：阶段内全部未完成任务截止日改为 due；
    mode='shift'：有截止日的未完成任务整体后移 days 天（可负）；无截止日的跳过计入 skipped。
    已完成任务不动（它们的日期是历史）。
    '''
    if mode not in ("set", "shift"):
        raise ValueError("mode 只能是 set 或 shift")
    conn = db.conn()
    ph = conn.execute(
        "SELECT id FROM workspace.plan_phases WHERE id = ? AND project_id = ?",
        (phase_id, project_id)).fetchone()
    if ph is None:
        raise KeyError("phase not found")
    if mode == "set":
        if not _due_ok(due):
            raise ValueError("due 必须是 YYYY-MM-DD")
    if not -365 <= days <= 365:
        raise ValueError("days 超出 ±365")
    rows = conn.execute(
        "SELECT id, due FROM workspace.todos WHERE phase_id = ? AND done = 0",
        (phase_id,)).fetchall()
    updated = 0
    skipped = 0
    for r in rows:
        if mode == "set":
            target = due
        else:
            if not r["due"]:
                skipped += 1
                continue
            target = (date.fromisoformat(r["due"]) + timedelta(days=days)).isoformat()
        conn.execute("UPDATE workspace.todos SET due = ? WHERE id = ?", (target, r["id"]))
        updated += 1
    conn.commit()
    audit_log("plan-phase-reschedule",
              "phase#%s mode=%s updated=%d" % (phase_id, mode, updated), ip=ip, user=user)
    return {"updated": updated, "skipped": skipped}
