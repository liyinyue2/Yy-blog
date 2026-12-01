"""个人空间只读服务：跨库聚合搜索 / 番茄钟列表。

Agent 工具层取数入口，SQL 与路由层保持完全一致（单一事实源）。
"""
import sqlite3

from app.core.database import db


def search(q: str) -> dict:
    """聚合搜索：文章 / 笔记 / 项目 / 文件 / 音乐 / 待办，每类最多 6 条。

    每一类独立 try：某张表结构异常（例如缺列、未迁移）只让这一类降级，
    其余类别照常返回，并在 degraded 里说明原因，避免"一个表坏了整个搜索不可用"。
    """
    q = (q or "").strip()[:80]
    if not q:
        return {"q": "", "groups": [], "degraded": []}
    like = f"%{q}%"
    conn = db.conn()
    groups: list[dict] = []
    degraded: list[dict] = []

    def collect(label: str, sql: str, params: tuple, build):
        try:
            rows = conn.execute(sql, params).fetchall()
        except sqlite3.Error as exc:
            degraded.append({"group": label, "error": f"{type(exc).__name__}: {exc}"})
            return []
        return [build(r) for r in rows]

    articles = collect(
        "文章",
        "SELECT slug, title, summary, kind FROM articles"
        " WHERE title LIKE ? OR summary LIKE ? ORDER BY published_at DESC LIMIT 6",
        (like, like),
        lambda r: {"title": r["title"], "kind": r["kind"], "url": f"/post/{r['slug']}"})
    if articles:
        groups.append({"type": "article", "label": "文章", "items": articles})

    notes = collect(
        "笔记",
        "SELECT id, title, substr(content, 1, 80) AS excerpt FROM workspace.notes"
        " WHERE title LIKE ? OR content LIKE ? ORDER BY updated_at DESC LIMIT 6",
        (like, like),
        lambda r: {"id": r["id"], "title": r["title"] or "(无标题)",
                   "excerpt": r["excerpt"]})
    if notes:
        groups.append({"type": "note", "label": "笔记", "items": notes})

    projects = collect(
        "项目",
        "SELECT slug, name, summary, status FROM projects"
        " WHERE name LIKE ? OR summary LIKE ? ORDER BY sort ASC LIMIT 6",
        (like, like),
        lambda r: {"name": r["name"], "status": r["status"],
                   "url": f"/projects/{r['slug']}.html"})
    if projects:
        groups.append({"type": "project", "label": "项目", "items": projects})

    files = collect(
        "文件",
        "SELECT id, original_name, size FROM files"
        " WHERE original_name LIKE ? ORDER BY id DESC LIMIT 6",
        (like,),
        lambda r: {"id": r["id"], "name": r["original_name"], "size": r["size"]})
    if files:
        groups.append({"type": "file", "label": "文件", "items": files})

    tracks = collect(
        "音乐",
        "SELECT id, title, artist FROM music.tracks"
        " WHERE title LIKE ? OR artist LIKE ? ORDER BY id DESC LIMIT 6",
        (like, like),
        lambda r: {"id": r["id"], "title": r["title"], "artist": r["artist"]})
    if tracks:
        groups.append({"type": "track", "label": "音乐", "items": tracks})

    todos = collect(
        "待办",
        "SELECT id, content, done, due FROM workspace.todos"
        " WHERE content LIKE ? ORDER BY id DESC LIMIT 6",
        (like,),
        lambda r: {"id": r["id"], "content": r["content"], "done": bool(r["done"]),
                   "due": r["due"] or ""})
    if todos:
        groups.append({"type": "todo", "label": "待办", "items": todos})

    return {"q": q, "groups": groups, "degraded": degraded}


# 番茄记录与待办/项目的跨库连接：pomodoro_sessions 在主库，
# workspace.todos 在 workspace 库、projects 在主库，ATTACH 后可一次 JOIN 完。
_POMO_SELECT = """SELECT s.id, s.label, s.minutes, s.completed, s.started_at,
                         s.todo_id, s.project_id,
                         COALESCE(t.content, '') AS todo_content,
                         COALESCE(p.name, '') AS project_name
                  FROM pomodoro_sessions s
                  LEFT JOIN workspace.todos t ON t.id = s.todo_id
                  LEFT JOIN projects p ON p.id = s.project_id"""


def list_pomodoro(limit: int = 20, offset: int = 0, project_id: int = -1,
                  after_id: int = 0) -> dict:
    """project_id=-1 全部；>0 只看某项目的专注；0 只看未归入项目的专注。

    after_id>0 时用 s.id < after_id 游标翻页；本表本来就按 id DESC 排序，
    因此游标模式与 offset 模式的顺序一致。
    """
    limit = max(1, min(int(limit), 100))
    offset = max(0, int(offset))
    cursor = max(0, int(after_id or 0))
    conn = db.conn()
    where, params = "", []
    if project_id >= 0:
        where = " WHERE s.project_id = ?"
        params.append(int(project_id))
    total = conn.execute(
        "SELECT COUNT(*) n FROM pomodoro_sessions s" + where, params).fetchone()["n"]
    if cursor:
        cwhere = where + (" AND " if where else " WHERE ") + "s.id < ?"
        cparams = params + [cursor]
        rows = [dict(r) for r in conn.execute(
            _POMO_SELECT + cwhere + " ORDER BY s.id DESC LIMIT ?", cparams + [limit + 1])]
        has_more = len(rows) > limit
        rows = rows[:limit]
        remaining = conn.execute(
            "SELECT COUNT(*) n FROM pomodoro_sessions s" + cwhere, cparams).fetchone()["n"]
        eff_offset = total - remaining
    else:
        rows = [dict(r) for r in conn.execute(
            _POMO_SELECT + where + " ORDER BY s.id DESC LIMIT ? OFFSET ?",
            params + [limit, offset])]
        has_more = offset + len(rows) < total
        eff_offset = offset
    today = conn.execute(
        "SELECT COUNT(*) n FROM pomodoro_sessions WHERE completed=1 AND started_at LIKE ?",
        (conn.execute("SELECT date('now','localtime') d").fetchone()["d"] + "%",)).fetchone()["n"]
    return {"items": rows, "total": total, "today": today, "limit": limit,
            "offset": eff_offset, "has_more": has_more,
            "next_offset": (eff_offset + len(rows)) if has_more else None,
            "next_cursor": (rows[-1]["id"] if has_more and rows else None),
            "after_id": cursor}


def focus_summary(days: int = 7) -> dict:
    """专注去向统计：今天与最近 N 天的分钟数，按项目/按天聚合。

    这是"番茄钟不只是一个计时器"的证据面 —— 分钟数最终要能回答
    "时间花在哪个项目上"，否则它只是娱乐性的倒计时。
    """
    days = max(1, min(int(days), 60))
    conn = db.conn()
    since = f"-{days - 1} days"
    by_project = [dict(r) for r in conn.execute(
        """SELECT s.project_id AS project_id,
                  COALESCE(p.name, '') AS project_name,
                  COALESCE(p.slug, '') AS project_slug,
                  COUNT(*) AS sessions, SUM(s.minutes) AS minutes
           FROM pomodoro_sessions s LEFT JOIN projects p ON p.id = s.project_id
           WHERE s.completed = 1 AND s.started_at >= date('now','localtime', ?)
           GROUP BY s.project_id ORDER BY minutes DESC""", (since,))]
    by_day = [dict(r) for r in conn.execute(
        """SELECT substr(started_at, 1, 10) AS day, COUNT(*) AS sessions,
                  SUM(minutes) AS minutes
           FROM pomodoro_sessions
           WHERE completed = 1 AND started_at >= date('now','localtime', ?)
           GROUP BY day ORDER BY day DESC""", (since,))]
    today = conn.execute(
        """SELECT COUNT(*) AS sessions, COALESCE(SUM(minutes), 0) AS minutes
           FROM pomodoro_sessions
           WHERE completed = 1 AND substr(started_at, 1, 10) = date('now','localtime')"""
    ).fetchone()
    return {"days": days,
            "today": {"sessions": today["sessions"], "minutes": today["minutes"]},
            "by_project": by_project, "by_day": by_day}


def create_pomodoro(label: str, minutes: int, completed: bool = True,
                    todo_id: int = 0, project_id: int = 0,
                    user: dict | None = None, ip: str = "-", source: str = "http") -> int:
    """记录一次番茄钟会话（只增不改，天然幂等友好）。

    todo_id / project_id 允许留空：番茄钟可以先独自跑，之后再补归属。
    传入时校验存在性，避免统计口径被脏 id 打散。
    """
    from datetime import datetime
    from app.core.audit import audit_log
    from app.modules.workspace import service as workspace_service

    todo_id = int(todo_id or 0)
    project_id = int(project_id or 0)
    if todo_id:
        todo = workspace_service.get_todo(todo_id)
        if todo is None:
            raise ValueError(f"待办 {todo_id} 不存在")
        if not project_id:
            project_id = int(todo.get("project_id") or 0)
    project_id = workspace_service.validate_project(project_id)

    conn = db.conn()
    cur = conn.execute(
        "INSERT INTO pomodoro_sessions (label, minutes, completed, started_at, todo_id, project_id)"
        " VALUES (?,?,?,?,?,?)",
        ((label or "").strip()[:120], int(minutes), 1 if completed else 0,
         datetime.now().isoformat(timespec="seconds"), todo_id, project_id))
    conn.commit()
    audit_log("pomodoro-create",
              f"min={minutes} todo={todo_id} project={project_id} completed={completed} via={source}",
              ip, user=(user or {}).get("username", "-"))
    return cur.lastrowid
