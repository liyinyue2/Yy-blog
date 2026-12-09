"""工作台模块：笔记 / 待办 / 书签（workspace.db），全部 admin 鉴权。"""
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from app.core.audit import audit_log
from app.core.database import db
from app.core.ratelimit import client_ip
from app.core.sanitize import sanitize_html
from app.core.security import require_admin
from app.modules.blog import convert as doc_convert
from app.modules.blog.models import BatchImportBody
from app.modules.workspace import service as workspace_service

router = APIRouter(prefix="/api/workspace", tags=["workspace"])

class NoteBody(BaseModel):
    title: str = Field(default="", max_length=200)
    content: str = Field(default="", max_length=100000)   # 富文本，入库前清洗


class TodoBody(BaseModel):
    content: str = Field(min_length=1, max_length=500)
    done: bool = False
    due: str = Field(default="", max_length=10)          # YYYY-MM-DD 或空
    priority: int = Field(default=0, ge=0, le=2)          # 0 普通 / 1 重要 / 2 紧急
    project_id: int = Field(default=0, ge=0)              # 0 = 未归入项目


class BookmarkBody(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    url: str = Field(min_length=1, max_length=2048)


def _check_url(url: str) -> str:
    from urllib.parse import urlparse
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https"):
        raise HTTPException(status_code=400, detail="书签 URL 仅支持 http/https")
    return url


def _paginate(limit: int, offset: int) -> tuple[int, int]:
    limit = max(1, min(int(limit), 100))   # 上限 100
    offset = max(0, int(offset))
    return limit, offset


# ---------- 笔记 ----------
@router.get("/notes")
def list_notes(limit: int = 20, offset: int = 0, user: dict = Depends(require_admin)):
    return workspace_service.list_notes(limit, offset)


@router.post("/notes")
def create_note(body: NoteBody, request: Request, user: dict = Depends(require_admin)):
    new_id = workspace_service.create_note(body.title, body.content,
                                           user=user, ip=client_ip(request))
    return {"ok": True, "id": new_id}


@router.post("/notes/import")
def import_notes(body: BatchImportBody, request: Request, user: dict = Depends(require_admin)):
    """批量把 Word / PDF / Markdown / TXT 文件解析为私人笔记。

    逐项处理：单个文件失败不影响其他文件，结果里逐条给出成功 id 或失败原因。
    所有内容经 workspace_service.create_note → sanitize_html 白名单清洗后入库。
    """
    ip = client_ip(request)
    results = []
    for item in body.files:
        filename = item.filename
        try:
            raw = doc_convert.decode_upload(filename, item.data)
            title, content = doc_convert.parse_document(filename, raw)
            stem = filename.rsplit(".", 1)[0].strip() or "未命名笔记"
            title = (title or "").strip()[:200] or stem[:200]
            if not content.strip():
                raise HTTPException(status_code=400, detail="未能从文件中提取到文本内容")
            nid = workspace_service.create_note(title, content, user=user, ip=ip,
                                                source="batch-import")
            results.append({"filename": filename, "ok": True, "id": nid, "title": title})
        except HTTPException as exc:
            results.append({"filename": filename, "ok": False, "error": exc.detail})
        except ImportError:
            results.append({"filename": filename, "ok": False,
                            "error": "服务器未安装文档解析库"})
        except Exception:
            audit_log("note-import-error", filename[:160], ip, user=user["username"])
            results.append({"filename": filename, "ok": False,
                            "error": "文件解析失败，请确认文件未损坏后重试"})
    ok_count = sum(1 for r in results if r["ok"])
    audit_log("note-import", f"total={len(results)} ok={ok_count}", ip, user=user["username"])
    return {"ok": True, "total": len(results), "created": ok_count,
            "failed": len(results) - ok_count, "results": results}


@router.put("/notes/{nid}")
def update_note(nid: int, body: NoteBody, request: Request, user: dict = Depends(require_admin)):
    conn = db.conn()
    cur = conn.execute(
        "UPDATE workspace.notes SET title=?, content=?, updated_at=? WHERE id=?",
        (body.title.strip()[:200], sanitize_html(body.content), _now(), nid))
    conn.commit()
    if cur.rowcount == 0:
        raise HTTPException(status_code=404, detail="笔记不存在")
    audit_log("note-update", f"id={nid}", client_ip(request), user=user["username"])
    return {"ok": True}


@router.delete("/notes/{nid}")
def delete_note(nid: int, request: Request, user: dict = Depends(require_admin)):
    conn = db.conn()
    cur = conn.execute("DELETE FROM workspace.notes WHERE id=?", (nid,))
    conn.commit()
    if cur.rowcount == 0:
        raise HTTPException(status_code=404, detail="笔记不存在")
    audit_log("note-delete", f"id={nid}", client_ip(request), user=user["username"])
    return {"ok": True, "deleted": nid}


# ---------- 待办 ----------
@router.get("/todos")
def list_todos(limit: int = 20, offset: int = 0, done: int = -1, project_id: int = -1,
               user: dict = Depends(require_admin)):
    return workspace_service.list_todos(limit, offset, done, project_id)


@router.post("/todos")
def create_todo(body: TodoBody, request: Request, user: dict = Depends(require_admin)):
    try:
        new_id = workspace_service.create_todo(
            body.content, body.due, body.priority, body.done, body.project_id,
            user=user, ip=client_ip(request))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return {"ok": True, "id": new_id}


@router.put("/todos/{tid}")
def toggle_todo(tid: int, body: TodoBody, request: Request, user: dict = Depends(require_admin)):
    try:
        ok = workspace_service.update_todo(
            tid, body.content, body.done, body.due, body.priority, body.project_id,
            user=user, ip=client_ip(request))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    if not ok:
        raise HTTPException(status_code=404, detail="待办不存在")
    return {"ok": True}


@router.delete("/todos/{tid}")
def delete_todo(tid: int, request: Request, user: dict = Depends(require_admin)):
    conn = db.conn()
    cur = conn.execute("DELETE FROM workspace.todos WHERE id=?", (tid,))
    conn.commit()
    if cur.rowcount == 0:
        raise HTTPException(status_code=404, detail="待办不存在")
    audit_log("todo-delete", f"id={tid}", client_ip(request), user=user["username"])
    return {"ok": True, "deleted": tid}


# ---------- 书签 ----------
@router.get("/bookmarks")
def list_bookmarks(limit: int = 20, offset: int = 0, user: dict = Depends(require_admin)):
    limit, offset = _paginate(limit, offset)
    conn = db.conn()
    rows = [dict(r) for r in conn.execute(
        "SELECT id, title, url, created_at FROM workspace.bookmarks ORDER BY id DESC LIMIT ? OFFSET ?",
        (limit, offset))]
    total = conn.execute("SELECT COUNT(*) n FROM workspace.bookmarks").fetchone()["n"]
    return {"items": rows, "total": total, "limit": limit, "offset": offset}


@router.post("/bookmarks")
def create_bookmark(body: BookmarkBody, request: Request, user: dict = Depends(require_admin)):
    conn = db.conn()
    cur = conn.execute(
        "INSERT INTO workspace.bookmarks (title, url, created_at) VALUES (?,?,?)",
        (body.title.strip()[:200], _check_url(body.url.strip()), _now()))
    conn.commit()
    audit_log("bookmark-create", f"id={cur.lastrowid}", client_ip(request), user=user["username"])
    return {"ok": True, "id": cur.lastrowid}


@router.delete("/bookmarks/{bid}")
def delete_bookmark(bid: int, request: Request, user: dict = Depends(require_admin)):
    conn = db.conn()
    cur = conn.execute("DELETE FROM workspace.bookmarks WHERE id=?", (bid,))
    conn.commit()
    if cur.rowcount == 0:
        raise HTTPException(status_code=404, detail="书签不存在")
    audit_log("bookmark-delete", f"id={bid}", client_ip(request), user=user["username"])
    return {"ok": True, "deleted": bid}


def _now() -> str:
    from datetime import datetime
    return datetime.now().isoformat(timespec="seconds")
