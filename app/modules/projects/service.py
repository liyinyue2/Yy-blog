"""项目中心服务：列表与创建（后台路由与 Agent 写工具共用，避免复制 SQL）。"""
import json
import re
import time
import unicodedata

from app.core.audit import audit_log
from app.core.database import db
from app.core.sanitize import sanitize_html

PROJECT_COLS = ("id, slug, name, summary, tech_stack, status, repo_url, demo_url,"
                " progress, sort, visibility, created_at, updated_at")
STATUSES = ("idea", "building", "maintained", "archived")
VISIBILITIES = ("public", "private")
SLUG_RE = re.compile(r"^[\w][\w-]{0,63}$", re.UNICODE)


def _row_out(row) -> dict:
    out = dict(row)
    try:
        out["tech_stack"] = json.loads(out.get("tech_stack") or "[]")
    except (TypeError, ValueError):
        out["tech_stack"] = []
    return out


def list_projects(visibility: str = "") -> list[dict]:
    """visibility 为空返回全部；'public' / 'private' 过滤。"""
    sql = f"SELECT {PROJECT_COLS} FROM projects"
    params: list = []
    if visibility in ("public", "private"):
        sql += " WHERE visibility = ?"
        params.append(visibility)
    sql += " ORDER BY sort ASC, id DESC"
    return [_row_out(r) for r in db.conn().execute(sql, params)]


def list_projects_page(visibility: str = "", limit: int = 20,
                       offset: int = 0) -> dict:
    """分页版本：供 Agent 工具使用（后台页面仍用 list_projects 取全量）。

    ORDER BY 末尾带 id，保证翻页键唯一，避免漏行/重复。
    """
    limit = max(1, min(int(limit), 100))
    offset = max(0, int(offset))
    where = ""
    params: list = []
    if visibility in ("public", "private"):
        where = " WHERE visibility = ?"
        params.append(visibility)
    conn = db.conn()
    rows = [_row_out(r) for r in conn.execute(
        f"SELECT {PROJECT_COLS} FROM projects{where}"
        " ORDER BY sort ASC, id DESC LIMIT ? OFFSET ?", params + [limit, offset])]
    total = conn.execute(f"SELECT COUNT(*) n FROM projects{where}", params).fetchone()["n"]
    return {"items": rows, "total": total, "limit": limit, "offset": offset}


def get_project(pid: int) -> dict | None:
    row = db.conn().execute(
        f"SELECT {PROJECT_COLS} FROM projects WHERE id = ?", (pid,)).fetchone()
    return _row_out(row) if row else None


def slugify(name: str, fallback_prefix: str = "project") -> str:
    text = unicodedata.normalize("NFKC", name).strip().lower()
    text = re.sub(r"[\s_]+", "-", text)
    text = re.sub(r"[^\w-]", "", text, flags=re.UNICODE).strip("-")
    return (text[:64] or fallback_prefix) if text else fallback_prefix


def clean_tech(items: list | None) -> str:
    cleaned = [str(t).strip()[:32] for t in (items or []) if t and str(t).strip()]
    return json.dumps(cleaned[:12], ensure_ascii=False)


def check_url(url: str, label: str) -> str:
    url = (url or "").strip()
    if url and not url.lower().startswith(("http://", "https://")):
        raise ValueError(f"{label} 必须以 http(s):// 开头")
    return url


def resolve_slug(conn, name: str, slug: str = "", current_id: int | None = None,
                 uniquify: bool = False) -> str:
    slug = (slug or slugify(name)).strip()
    if not SLUG_RE.fullmatch(slug):
        if uniquify:
            slug = f"project-{int(time.time())}"
        else:
            raise ValueError("slug 只能包含字母、数字、下划线和中划线（1-64 位，字母开头）")
    row = conn.execute("SELECT id FROM projects WHERE slug = ?", (slug,)).fetchone()
    if row and row["id"] != current_id:
        if not uniquify:
            raise ValueError(f"slug 已被占用：{slug}")
        n = 2
        base = slug[:60]
        while conn.execute("SELECT id FROM projects WHERE slug = ?",
                           (f"{base}-{n}",)).fetchone():
            n += 1
            if n > 80:
                return f"{base[:40]}-{int(time.time())}"
        slug = f"{base}-{n}"
    return slug


def create_project(name: str, summary: str = "", description: str = "",
                   tech_stack: list | None = None, status: str = "idea",
                   repo_url: str = "", demo_url: str = "", progress: int = 0,
                   sort: int = 0, visibility: str = "private", slug: str = "",
                   uniquify_slug: bool = True,
                   user: dict | None = None, ip: str = "-", source: str = "http",
                   commit: bool = True) -> dict:
    """创建项目。校验失败抛 ValueError。Agent 默认 uniquify_slug，避免同名撞车。"""
    name = (name or "").strip()[:120]
    if not name:
        raise ValueError("项目名称不能为空")
    if status not in STATUSES:
        raise ValueError(f"status 取值不合法，允许：{', '.join(STATUSES)}")
    if visibility not in VISIBILITIES:
        raise ValueError("visibility 只能是 public 或 private")
    progress = max(0, min(int(progress or 0), 100))

    conn = db.conn()
    resolved = resolve_slug(conn, name, slug, None, uniquify=uniquify_slug)
    cur = conn.execute(
        """INSERT INTO projects
           (slug, name, summary, description, tech_stack, status, repo_url, demo_url,
            progress, sort, visibility, updated_at)
           VALUES (?,?,?,?,?,?,?,?,?,?,?,datetime('now','localtime'))""",
        (resolved, name, (summary or "").strip()[:500],
         sanitize_html(description or ""), clean_tech(tech_stack), status,
         check_url(repo_url, "仓库链接"), check_url(demo_url, "演示链接"),
         progress, int(sort or 0), visibility))
    if commit:
        conn.commit()
    pid = cur.lastrowid
    audit_log("project-create", f"{resolved} (id={pid}) via={source}",
              ip, user=(user or {}).get("username", "-"))
    return {"ok": True, "id": pid, "slug": resolved, "name": name,
            "status": status, "visibility": visibility}
