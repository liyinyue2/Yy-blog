"""个人知识关联模块（Agent B 交付区）。

对外端点（挂载前缀 /api/space/knowledge）：
  GET    /links?note_id=           某笔记已落库的关联实体（auto + manual）
  GET    /related?q=               按关键词找相关笔记（无命中返回空列表）
  GET    /related?project_id=      按项目目标推荐相关笔记
  GET    /overview?limit=          知识关联视图（节点 + 边）
  POST   /links/sync               重算并落库某笔记的自动关联（幂等）
  POST   /links                    人工建立关联（origin=manual）
  DELETE /links/{id}               解除关联
"""
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field

from app.core.audit import audit_log
from app.core.ratelimit import client_ip
from app.core.security import require_admin
from app.modules.knowledge import service

router = APIRouter(prefix="/api/space/knowledge", tags=["knowledge"])


class LinkBody(BaseModel):
    note_id: int = Field(ge=1)
    target_type: str = Field(max_length=12, description="project / todo / article / note")
    target_id: int = Field(ge=1)
    weight: float = Field(default=3.0, ge=0, le=10)


class SyncBody(BaseModel):
    note_id: int = Field(ge=1)


@router.get("/links")
def list_links(note_id: int = Query(ge=1), user: dict = Depends(require_admin)):
    try:
        return {"note_id": note_id, "items": service.links_of_note(note_id)}
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.get("/related")
def related(q: str = Query(default="", max_length=80),
            project_id: int = Query(default=-1, ge=-1),
            limit: int = Query(default=8, ge=1, le=50),
            offset: int = Query(default=0, ge=0),
            user: dict = Depends(require_admin)):
    """两种模式互斥：传 project_id 走项目推荐，否则按关键词。"""
    try:
        if project_id > 0:
            return service.recommend_for_project(project_id, limit, offset)
        return service.related_notes(q, limit, offset)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.get("/overview")
def overview(limit: int = Query(default=8, ge=1, le=20),
             user: dict = Depends(require_admin)):
    return service.overview(limit)


@router.post("/links/sync")
def sync_links(body: SyncBody, request: Request, user: dict = Depends(require_admin)):
    try:
        out = service.sync_note(body.note_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    audit_log("note-link-sync", f"note={body.note_id} links={out['synced']}",
              client_ip(request), user=user.get("username", "-"))
    return out


@router.post("/links")
def create_link(body: LinkBody, request: Request, user: dict = Depends(require_admin)):
    try:
        out = service.add_link(body.note_id, body.target_type, body.target_id, body.weight)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    audit_log("note-link-create",
              f"note={body.note_id} {body.target_type}={body.target_id}",
              client_ip(request), user=user.get("username", "-"))
    return out


@router.delete("/links/{link_id}")
def delete_link(link_id: int, request: Request, user: dict = Depends(require_admin)):
    try:
        out = service.remove_link(link_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    audit_log("note-link-delete", f"link={link_id}", client_ip(request),
              user=user.get("username", "-"))
    return out
