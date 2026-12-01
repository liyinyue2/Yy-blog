"""网盘只读服务：文件元数据列表（不含二进制内容）。

Agent 工具只允许看元信息；下载接口不暴露为工具。
"""
from app.core.database import db


def list_files(limit: int = 50, offset: int = 0, q: str = "", star: int = -1) -> list[dict]:
    """q 文件名模糊搜索；star=1 仅收藏 / 0 仅未收藏 / 其余全部。"""
    limit = max(1, min(int(limit), 100))
    offset = max(0, int(offset))
    sql = "SELECT id, original_name, size, mime, is_starred, created_at FROM files"
    params: list = []
    conds: list[str] = []
    if q.strip():
        conds.append("original_name LIKE ?")
        params.append(f"%{q.strip()}%")
    if star in (0, 1):
        conds.append("is_starred = ?")
        params.append(star)
    if conds:
        sql += " WHERE " + " AND ".join(conds)
    sql += " ORDER BY is_starred DESC, id DESC LIMIT ? OFFSET ?"
    params += [limit, offset]
    return [dict(r) for r in db.conn().execute(sql, params)]


def list_files_page(limit: int = 20, offset: int = 0, q: str = "",
                    star: int = -1, after_id: int = 0) -> dict:
    """分页版本（Agent 工具用）：多带一个 total，便于给出下一页信息。

    after_id>0 时按 id < after_id + ORDER BY id DESC 走游标；is_starred 可能变化，
    不能作为游标排序键。
    """
    limit = max(1, min(int(limit), 100))
    offset = max(0, int(offset))
    cursor = max(0, int(after_id or 0))
    conds: list[str] = []
    params: list = []
    if q.strip():
        conds.append("original_name LIKE ?")
        params.append(f"%{q.strip()}%")
    if star in (0, 1):
        conds.append("is_starred = ?")
        params.append(star)
    where = (" WHERE " + " AND ".join(conds)) if conds else ""
    conn = db.conn()
    total = conn.execute("SELECT COUNT(*) n FROM files" + where, params).fetchone()["n"]
    if cursor:
        cwhere = where + (" AND " if where else " WHERE ") + "id < ?"
        cparams = params + [cursor]
        rows = [dict(r) for r in conn.execute(
            "SELECT id, original_name, size, mime, is_starred, created_at FROM files"
            + cwhere + " ORDER BY id DESC LIMIT ?", cparams + [limit + 1])]
        has_more = len(rows) > limit
        rows = rows[:limit]
        remaining = conn.execute(
            "SELECT COUNT(*) n FROM files" + cwhere, cparams).fetchone()["n"]
        eff_offset = total - remaining
    else:
        rows = [dict(r) for r in conn.execute(
            "SELECT id, original_name, size, mime, is_starred, created_at FROM files"
            + where + " ORDER BY is_starred DESC, id DESC LIMIT ? OFFSET ?",
            params + [limit, offset])]
        has_more = offset + len(rows) < total
        eff_offset = offset
    return {"items": rows, "total": total, "limit": limit, "offset": eff_offset,
            "has_more": has_more,
            "next_offset": (eff_offset + len(rows)) if has_more else None,
            "next_cursor": (rows[-1]["id"] if has_more and rows else None),
            "after_id": cursor}
