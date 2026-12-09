"""工作台服务：笔记 / 待办读写（workspace.db）。

Agent 工具层通过本模块读写，避免在工具里复制一份 SQL（单一事实源）。
路由层同样调用这里，HTTP 与工具共用同一条路径。
写函数显式接收 user / ip：审计需要，但它们与 HTTP 无关，工具可直接调用。
"""
from datetime import datetime
import logging

from app.core.audit import audit_log
from app.core.database import db
from app.core.sanitize import sanitize_html

logger = logging.getLogger(__name__)


def paginate(limit: int, offset: int) -> tuple[int, int]:
    """统一分页约束：limit 1-100，offset ≥0（与路由层原有行为一致）。"""
    limit = max(1, min(int(limit), 100))
    offset = max(0, int(offset))
    return limit, offset


def list_notes(limit: int = 20, offset: int = 0) -> dict:
    limit, offset = paginate(limit, offset)
    conn = db.conn()
    rows = [dict(r) for r in conn.execute(
        "SELECT id, title, content, created_at, updated_at FROM workspace.notes"
        " ORDER BY id DESC LIMIT ? OFFSET ?", (limit, offset))]
    total = conn.execute("SELECT COUNT(*) n FROM workspace.notes").fetchone()["n"]
    return {"items": rows, "total": total, "limit": limit, "offset": offset}


def list_todos(limit: int = 20, offset: int = 0, done: int = -1, project_id: int = -1,
               after_id: int = 0) -> dict:
    """done=-1 全部 / 1 已完成 / 0 未完成（工具侧需要按状态过滤）。

    project_id=-1 全部；>0 只看该项目的任务；0 只看"未归入项目"的任务。
    项目名用 LEFT JOIN 一次性带出（projects 在 main 库，todos 在 workspace 库，
    ATTACH 后可直接跨库 JOIN，避免前端再发 N 个请求）。

    after_id>0 走游标分页：WHERE t.id < after_id 且按 t.id DESC 排序（游标模式下
    不再按 done/priority 排序，否则 keyset 条件与排序键不一致会漏行）。
    offset 仍按原排序工作；两种模式不要混用。返回的 offset 在游标模式下表示
    "已跳过条数"，让执行器的分页信封能算出正确的 has_more。
    """
    limit, offset = paginate(limit, offset)
    cursor = max(0, int(after_id or 0))
    conn = db.conn()
    clauses: list[str] = []
    params: list = []
    if done in (0, 1):
        clauses.append("t.done = ?")
        params.append(done)
    if project_id >= 0:
        clauses.append("t.project_id = ?")
        params.append(int(project_id))
    where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
    total = conn.execute(
        "SELECT COUNT(*) n FROM workspace.todos t" + where, params).fetchone()["n"]

    if cursor:
        cwhere = where + (" AND " if where else " WHERE ") + "t.id < ?"
        cparams = params + [cursor]
        rows = [dict(r) for r in conn.execute(
            "SELECT t.id, t.content, t.done, t.due, t.priority, t.created_at, t.project_id,"
            "       COALESCE(p.name, '') AS project_name"
            " FROM workspace.todos t LEFT JOIN projects p ON p.id = t.project_id" + cwhere +
            " ORDER BY t.id DESC LIMIT ?", cparams + [limit + 1])]
        has_more = len(rows) > limit
        rows = rows[:limit]
        remaining = conn.execute(
            "SELECT COUNT(*) n FROM workspace.todos t" + cwhere, cparams).fetchone()["n"]
        eff_offset = total - remaining
    else:
        rows = [dict(r) for r in conn.execute(
            "SELECT t.id, t.content, t.done, t.due, t.priority, t.created_at, t.project_id,"
            "       COALESCE(p.name, '') AS project_name"
            " FROM workspace.todos t LEFT JOIN projects p ON p.id = t.project_id" + where +
            " ORDER BY t.done ASC, t.priority DESC, t.id DESC LIMIT ? OFFSET ?",
            params + [limit, offset])]
        has_more = offset + len(rows) < total
        eff_offset = offset

    return {"items": rows, "total": total, "limit": limit, "offset": eff_offset,
            "has_more": has_more,
            "next_offset": (eff_offset + len(rows)) if has_more else None,
            "next_cursor": (rows[-1]["id"] if has_more and rows else None),
            "after_id": cursor}


def now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def validate_due(due: str) -> str:
    """due 必须是 YYYY-MM-DD 或空；非法直接抛 ValueError（调用方转 400 / 工具错误）。"""
    due = (due or "").strip()
    if not due:
        return ""
    try:
        datetime.strptime(due, "%Y-%m-%d")
    except ValueError as exc:
        raise ValueError("due 需为 YYYY-MM-DD 格式或留空") from exc
    return due


# ---------- 写：待办 ----------

def validate_project(project_id: int) -> int:
    """project_id 0 表示不归属任何项目；非 0 必须真实存在，否则抛 ValueError。

    跨库没法定外键，这个校验就是唯一的完整性防线：脏 id 会让"专注去向"统计
    静默落空，比报错更难查。
    """
    project_id = int(project_id or 0)
    if project_id == 0:
        return 0
    row = db.conn().execute(
        "SELECT 1 FROM projects WHERE id = ?", (project_id,)).fetchone()
    if row is None:
        raise ValueError(f"项目 {project_id} 不存在")
    return project_id


def create_todo(content: str, due: str = "", priority: int = 0, done: bool = False,
                project_id: int = 0,
                user: dict | None = None, ip: str = "-", source: str = "http",
                commit: bool = True) -> int:
    content = (content or "").strip()[:500]
    if not content:
        raise ValueError("待办内容不能为空")
    due = validate_due(due)
    project_id = validate_project(project_id)
    conn = db.conn()
    stamp = now()
    cur = conn.execute(
        "INSERT INTO workspace.todos"
        " (content, done, due, priority, project_id, created_at, completed_at)"
        " VALUES (?,?,?,?,?,?,?)",
        (content, 1 if done else 0, due, int(priority), project_id, stamp,
         stamp if done else ""))
    if commit:
        conn.commit()
    audit_log("todo-create", f"id={cur.lastrowid} project={project_id} via={source}",
              ip, user=(user or {}).get("username", "-"))
    return cur.lastrowid


def update_todo(tid: int, content: str, done: bool, due: str, priority: int,
                project_id: int = 0,
                user: dict | None = None, ip: str = "-", source: str = "http") -> bool:
    content = (content or "").strip()[:500]
    if not content:
        raise ValueError("待办内容不能为空")
    due = validate_due(due)
    project_id = validate_project(project_id)
    conn = db.conn()
    old = conn.execute(
        "SELECT done, completed_at FROM workspace.todos WHERE id = ?", (tid,)).fetchone()
    if old is None:
        return False

    new_done = 1 if done else 0
    completed_at = old["completed_at"] or ""
    if new_done:
        # 0→1 才写当前时间；重复标记完成保留原值，避免每次编辑都重置完成时间。
        # 历史行若 done=1 但值为空（例如迁移前直接写入），此处补一次。
        if not old["done"] or not completed_at:
            completed_at = now()
    else:
        completed_at = ""

    cur = conn.execute(
        "UPDATE workspace.todos"
        " SET content=?, done=?, due=?, priority=?, project_id=?, completed_at=?"
        " WHERE id=?",
        (content, new_done, due, int(priority), project_id, completed_at, tid))
    conn.commit()
    if cur.rowcount == 0:
        return False
    audit_log("todo-update", f"id={tid} via={source}", ip, user=(user or {}).get("username", "-"))

    # P3.0：完成一项"重要任务"时顺手播报一句（HTTP 与 Agent 工具共用本函数，
    # 所以这是唯一入口）。**播报失败绝不能影响待办写入** —— 整个 emit 包在
    # try/except 里，失败只记日志。
    if new_done == 1 and not old["done"] and int(priority or 0) >= 1:
        _announce_task_done(tid, content, int(priority or 0), user)
    return True


def _announce_task_done(tid: int, content: str, priority: int, user: dict | None) -> None:
    """完成重要任务 → 一条 `task_done` 事件（scope=todo:{id}，窗口按事件恒键）。

    同一待办反复勾选/取消/再勾选只会有 1 条：窗口里带的是待办 id，
    不是时间戳。要让它再播一次，得换一个待办。
    """
    uid = int((user or {}).get("id") or 0)
    if uid <= 0:
        return
    try:
        from app.modules.assistant import events as assistant_events

        today = datetime.now().strftime("%Y-%m-%d")
        done_today = db.conn().execute(
            "SELECT COUNT(*) AS n FROM workspace.todos"
            " WHERE done = 1 AND substr(completed_at, 1, 10) = ?", (today,)).fetchone()["n"]
        assistant_events.emit(
            uid, "task_done", scope=f"todo:{tid}", window=f"event:{tid}",
            payload={"todo_id": int(tid), "content": content, "priority": int(priority),
                     "done_today": int(done_today)},
            source_type="todo", source_ref=str(tid))
    except Exception:                                  # noqa: BLE001
        logger.warning("assistant: task_done 播报失败 todo_id=%s", tid, exc_info=True)


def get_todo(tid: int) -> dict | None:
    row = db.conn().execute(
        "SELECT id, content, done, due, priority, project_id FROM workspace.todos WHERE id = ?",
        (tid,)).fetchone()
    return dict(row) if row else None


# ---------- 写：笔记 ----------

def create_note(title: str, content: str, user: dict | None = None, ip: str = "-",
                source: str = "http") -> int:
    conn = db.conn()
    cur = conn.execute(
        "INSERT INTO workspace.notes (title, content, created_at, updated_at) VALUES (?,?,?,?)",
        ((title or "").strip()[:200], sanitize_html(content or ""), now(), now()))
    conn.commit()
    audit_log("note-create", f"id={cur.lastrowid} via={source}",
              ip, user=(user or {}).get("username", "-"))
    return cur.lastrowid
